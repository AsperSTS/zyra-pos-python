"""Carga del staging hacia la base de Zyra.

Idempotente: cada registro importado guarda su `external_id`, así que volver a
correr la carga actualiza en vez de duplicar. Eso permite migrar, revisar el
resultado, corregir el perfil y repetir sin borrar nada.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from zyra.data.database import session_scope
from zyra.data.models import (
    Category,
    Customer,
    Expense,
    Loan,
    Product,
    Sale,
    SaleItem,
)
from zyra.migration.eleventa.mapping import LOAD_ORDER, Profile
from zyra.migration.staging import StagingDB

TRUTHY = {"1", "S", "SI", "SÍ", "T", "TRUE", "Y", "YES", "V", "VERDADERO"}
FALSY = {"0", "N", "NO", "F", "FALSE", "FALSO"}

DATE_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y",
)


@dataclass
class ImportReport:
    """Qué se cargó y qué se saltó. Se imprime al final de `load`."""

    created: dict[str, int] = field(default_factory=dict)
    updated: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def bump(self, bucket: dict[str, int], entity: str) -> None:
        bucket[entity] = bucket.get(entity, 0) + 1

    def render(self) -> str:
        lines = ["", "Resumen de la importación", "─" * 46]
        entities = sorted(
            set(self.created) | set(self.updated) | set(self.skipped)
        )
        if not entities:
            lines.append("  No se importó nada. ¿El perfil tiene source_table?")
        for entity in entities:
            lines.append(
                f"  {entity:<14} nuevos {self.created.get(entity, 0):>6}"
                f"   actualizados {self.updated.get(entity, 0):>6}"
                f"   omitidos {self.skipped.get(entity, 0):>6}"
            )
        if self.warnings:
            lines.append("")
            lines.append(f"Avisos ({len(self.warnings)}):")
            for warning in self.warnings[:20]:
                lines.append(f"  • {warning}")
            if len(self.warnings) > 20:
                lines.append(f"  … y {len(self.warnings) - 20} más.")
        return "\n".join(lines)


# ── Conversores ──────────────────────────────────────────────────────────


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _number(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("$", "").replace(",", "")
    try:
        return float(text)
    except ValueError:
        return default


def _boolean(value: Any, default: bool = True) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().upper()
    if text in TRUTHY:
        return True
    if text in FALSY:
        return False
    return default


def _datetime(value: Any, default: _dt.datetime | None = None) -> _dt.datetime | None:
    if value is None or value == "":
        return default
    if isinstance(value, _dt.datetime):
        return value
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return _dt.datetime.fromisoformat(text)
    except ValueError:
        return default


def _get(row, column: str | None, default: Any = None) -> Any:
    if not column:
        return default
    try:
        value = row[column]
    except (IndexError, KeyError):
        return default
    return default if value is None else value


# ── Carga ────────────────────────────────────────────────────────────────


def load_from_staging(
    staging_path: str, profile: Profile, dry_run: bool = False
) -> ImportReport:
    """Recorre las entidades en orden de dependencia y las escribe en Zyra."""
    report = ImportReport()

    with StagingDB(staging_path) as staging:
        # external_id de origen -> id de Zyra, para resolver referencias.
        id_maps: dict[str, dict[str, int]] = {name: {} for name in LOAD_ORDER}

        for entity in LOAD_ORDER:
            entity_map = profile.entities.get(entity)
            if entity_map is None or not entity_map.resolved:
                report.warnings.append(f"{entity}: sin tabla de origen, se omite.")
                continue
            if not staging.has_table(entity_map.source_table):
                report.warnings.append(
                    f"{entity}: la tabla '{entity_map.source_table}' no está en el staging."
                )
                continue

            handler = _HANDLERS.get(entity)
            if handler is None:
                continue

            rows = staging.rows(entity_map.source_table)
            logger.info(f"{entity}: {len(rows)} filas desde {entity_map.source_table}")
            if dry_run:
                report.created[entity] = len(rows)
                continue

            handler(rows, entity_map.columns, id_maps, report)

    return report


def _upsert(session, model, external_id: str, values: dict, entity: str, report: ImportReport):
    """Inserta o actualiza según `external_id`. Devuelve la instancia."""
    instance = None
    if external_id:
        instance = (
            session.query(model).filter(model.external_id == external_id).first()
        )
    if instance is None:
        instance = model(external_id=external_id or None, **values)
        session.add(instance)
        session.flush()
        report.bump(report.created, entity)
    else:
        for key, value in values.items():
            setattr(instance, key, value)
        report.bump(report.updated, entity)
    return instance


def _load_categories(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            name = _text(_get(row, columns.get("name")))
            if not name:
                report.bump(report.skipped, "categories")
                continue
            external_id = _text(_get(row, columns.get("external_id")))

            existing = session.query(Category).filter(Category.name == name).first()
            if existing is None:
                existing = Category(name=name)
                session.add(existing)
                session.flush()
                report.bump(report.created, "categories")
            else:
                report.bump(report.updated, "categories")
            if external_id:
                id_maps["categories"][external_id] = existing.id


def _load_products(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        seen_barcodes: set[str] = set()
        for row in rows:
            name = _text(_get(row, columns.get("name")))
            if not name:
                report.bump(report.skipped, "products")
                continue

            external_id = _text(_get(row, columns.get("external_id")))
            barcode = _text(_get(row, columns.get("barcode"))) or external_id
            if not barcode:
                report.warnings.append(f"Producto sin código: {name}")
                report.bump(report.skipped, "products")
                continue

            # El barcode es UNIQUE en Zyra; Eleventa a veces trae duplicados.
            if barcode in seen_barcodes:
                barcode = f"{barcode}-{external_id or len(seen_barcodes)}"
                report.warnings.append(f"Código duplicado renombrado a {barcode} ({name})")
            seen_barcodes.add(barcode)

            category_ref = _text(_get(row, columns.get("category_ref")))
            values = {
                "barcode": barcode,
                "name": name,
                "description": _text(_get(row, columns.get("description"))),
                "cost_price": _number(_get(row, columns.get("cost_price"))),
                "sale_price": _number(_get(row, columns.get("sale_price"))),
                "stock": _number(_get(row, columns.get("stock"))),
                "stock_min": _number(_get(row, columns.get("stock_min")), 5.0),
                "category_id": id_maps["categories"].get(category_ref),
                "active": _boolean(_get(row, columns.get("active")), True),
            }
            product = _upsert(session, Product, external_id, values, "products", report)
            if external_id:
                id_maps["products"][external_id] = product.id
            id_maps["products"].setdefault(barcode, product.id)


def _load_customers(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            name = _text(_get(row, columns.get("name")))
            if not name:
                report.bump(report.skipped, "customers")
                continue
            external_id = _text(_get(row, columns.get("external_id")))
            values = {
                "name": name,
                "phone": _text(_get(row, columns.get("phone"))),
                "email": _text(_get(row, columns.get("email"))),
                "notes": _text(_get(row, columns.get("notes"))),
                "credit_limit": _number(_get(row, columns.get("credit_limit"))),
            }
            customer = _upsert(session, Customer, external_id, values, "customers", report)
            if external_id:
                id_maps["customers"][external_id] = customer.id


def _load_sales(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            external_id = _text(_get(row, columns.get("external_id")))
            total = _number(_get(row, columns.get("total")))
            date = _datetime(_get(row, columns.get("date")), _dt.datetime.now())
            customer_ref = _text(_get(row, columns.get("customer_ref")))

            values = {
                "date": date,
                "total": total,
                "payment": _number(_get(row, columns.get("payment")), total),
                "change": _number(_get(row, columns.get("change"))),
                "payment_method": _text(
                    _get(row, columns.get("payment_method")), "efectivo"
                ).lower()
                or "efectivo",
                "notes": _text(_get(row, columns.get("notes"))),
                "customer_id": id_maps["customers"].get(customer_ref),
            }
            sale = _upsert(session, Sale, external_id, values, "sales", report)
            if external_id:
                id_maps["sales"][external_id] = sale.id


def _load_sale_items(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            sale_ref = _text(_get(row, columns.get("sale_ref")))
            product_ref = _text(_get(row, columns.get("product_ref")))
            sale_id = id_maps["sales"].get(sale_ref)
            product_id = id_maps["products"].get(product_ref)

            if sale_id is None:
                report.bump(report.skipped, "sale_items")
                continue

            quantity = _number(_get(row, columns.get("quantity")), 1.0)
            unit_price = _number(_get(row, columns.get("unit_price")))
            subtotal = _number(
                _get(row, columns.get("subtotal")), quantity * unit_price
            )
            external_id = _text(_get(row, columns.get("external_id")))

            values = {
                "sale_id": sale_id,
                "product_id": product_id,
                "quantity": quantity,
                "unit_price": unit_price,
                "unit_cost": _number(_get(row, columns.get("unit_cost"))),
                "subtotal": subtotal,
            }
            # SaleItem no tiene external_id: se identifica por venta+producto.
            existing = (
                session.query(SaleItem)
                .filter(
                    SaleItem.sale_id == sale_id,
                    SaleItem.product_id == product_id,
                    SaleItem.unit_price == unit_price,
                )
                .first()
                if product_id
                else None
            )
            if existing is None:
                session.add(SaleItem(**values))
                report.bump(report.created, "sale_items")
            else:
                report.bump(report.updated, "sale_items")
            del external_id


def _load_loans(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            customer_ref = _text(_get(row, columns.get("customer_ref")))
            customer_id = id_maps["customers"].get(customer_ref)
            name = _text(_get(row, columns.get("customer_name")))

            if not name and customer_id:
                customer = session.get(Customer, customer_id)
                name = customer.name if customer else ""
            if not name:
                report.bump(report.skipped, "loans")
                continue

            amount = _number(_get(row, columns.get("amount")))
            paid = _number(_get(row, columns.get("amount_paid")))
            is_paid = _boolean(_get(row, columns.get("is_paid")), False) or (
                amount > 0 and abs(amount - paid) < 0.01
            )
            external_id = _text(_get(row, columns.get("external_id")))

            values = {
                "customer_id": customer_id,
                "customer_name": name,
                "amount": amount,
                "amount_paid": paid,
                "date_issued": _datetime(
                    _get(row, columns.get("date_issued")), _dt.datetime.now()
                ),
                "date_paid": _datetime(_get(row, columns.get("date_paid"))),
                "is_paid": is_paid,
                "notes": _text(_get(row, columns.get("notes"))),
            }
            _upsert(session, Loan, external_id, values, "loans", report)


def _load_expenses(rows, columns, id_maps, report) -> None:
    with session_scope() as session:
        for row in rows:
            description = _text(_get(row, columns.get("description")))
            amount = _number(_get(row, columns.get("amount")))
            if not description or amount <= 0:
                report.bump(report.skipped, "expenses")
                continue
            external_id = _text(_get(row, columns.get("external_id")))
            values = {
                "date": _datetime(
                    _get(row, columns.get("date")), _dt.datetime.now()
                ),
                "description": description,
                "amount": amount,
                "category": _text(_get(row, columns.get("category")), "Otro") or "Otro",
            }
            _upsert(session, Expense, external_id, values, "expenses", report)


_HANDLERS = {
    "categories": _load_categories,
    "products": _load_products,
    "customers": _load_customers,
    "sales": _load_sales,
    "sale_items": _load_sale_items,
    "loans": _load_loans,
    "expenses": _load_expenses,
}
