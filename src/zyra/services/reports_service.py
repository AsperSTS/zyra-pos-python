"""Agregados para dashboard y reportes."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

import pandas as pd
from sqlalchemy import func

from zyra.data.database import session_scope
from zyra.data.models import Category, Product, Sale, SaleItem

GROUP_DAY = "Por Día"
GROUP_WEEK = "Por Semana"
GROUP_MONTH = "Por Mes"

_GROUP_FORMATS = {
    GROUP_DAY: "%d/%m",
    GROUP_WEEK: "Sem %U",
    GROUP_MONTH: "%b %Y",
}


@dataclass(frozen=True)
class PeriodReport:
    """Resultado de un reporte por rango de fechas."""

    frame: pd.DataFrame  # columnas: period, tickets, ingresos, costo, utilidad
    total_revenue: float
    total_profit: float
    total_cost: float
    ticket_count: int

    @property
    def margin_pct(self) -> float:
        return (self.total_profit / self.total_revenue * 100) if self.total_revenue else 0.0

    @property
    def avg_ticket(self) -> float:
        return self.total_revenue / self.ticket_count if self.ticket_count else 0.0

    @property
    def is_empty(self) -> bool:
        return self.frame.empty


def empty_report() -> PeriodReport:
    frame = pd.DataFrame(
        columns=["period", "tickets", "ingresos", "costo", "utilidad"]
    )
    return PeriodReport(frame, 0.0, 0.0, 0.0, 0)


def period_report(
    date_from: _dt.datetime, date_to: _dt.datetime, group: str = GROUP_DAY
) -> PeriodReport:
    """Ingresos/costo/utilidad agrupados.

    El costo sale de `SaleItem.unit_cost` (congelado al vender), no del costo
    actual del producto: así los reportes de meses pasados no se mueven cuando
    cambian los precios de compra.
    """
    with session_scope() as session:
        rows = (
            session.query(
                Sale.id,
                Sale.date,
                Sale.total,
                func.coalesce(
                    func.sum(SaleItem.unit_cost * SaleItem.quantity), 0.0
                ).label("cost"),
            )
            .outerjoin(SaleItem, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= date_from, Sale.date <= date_to)
            .group_by(Sale.id)
            .order_by(Sale.date)
            .all()
        )

    if not rows:
        return empty_report()

    frame = pd.DataFrame(rows, columns=["id", "date", "total", "cost"])
    frame["date"] = pd.to_datetime(frame["date"])
    frame["profit"] = frame["total"] - frame["cost"]
    frame["period"] = frame["date"].dt.strftime(_GROUP_FORMATS.get(group, "%d/%m"))

    grouped = (
        frame.groupby("period", sort=False)
        .agg(
            tickets=("id", "count"),
            ingresos=("total", "sum"),
            costo=("cost", "sum"),
            utilidad=("profit", "sum"),
        )
        .reset_index()
    )

    return PeriodReport(
        frame=grouped,
        total_revenue=float(frame["total"].sum()),
        total_profit=float(frame["profit"].sum()),
        total_cost=float(frame["cost"].sum()),
        ticket_count=int(len(frame)),
    )


def sales_by_day(days: int = 14) -> list[tuple[str, float]]:
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as session:
        rows = (
            session.query(func.date(Sale.date), func.sum(Sale.total))
            .filter(Sale.date >= since)
            .group_by(func.date(Sale.date))
            .order_by(func.date(Sale.date))
            .all()
        )
    return [(str(day), float(total or 0.0)) for day, total in rows]


def sales_by_category(days: int = 14) -> list[tuple[str, float]]:
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as session:
        rows = (
            session.query(Category.name, func.sum(SaleItem.subtotal))
            .join(Product, SaleItem.product_id == Product.id)
            .join(Category, Product.category_id == Category.id)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .group_by(Category.name)
            .all()
        )
    return [(name, float(total or 0.0)) for name, total in rows]


def top_products(days: int = 14, limit: int = 5) -> list[tuple[str, float, float]]:
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as session:
        rows = (
            session.query(
                Product.name,
                func.sum(SaleItem.quantity),
                func.sum(SaleItem.subtotal),
            )
            .join(SaleItem, Product.id == SaleItem.product_id)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .group_by(Product.id)
            .order_by(func.sum(SaleItem.quantity).desc())
            .limit(limit)
            .all()
        )
    return [(name, float(qty or 0), float(rev or 0)) for name, qty, rev in rows]


def export_sales_csv(
    path: str, date_from: _dt.datetime, date_to: _dt.datetime
) -> int:
    """Exporta las ventas del rango. Devuelve cuántas filas escribió."""
    import csv

    with session_scope() as session:
        sales = (
            session.query(Sale)
            .filter(Sale.date >= date_from, Sale.date <= date_to)
            .order_by(Sale.date)
            .all()
        )
        records = [
            (
                s.id,
                s.date.strftime("%Y-%m-%d %H:%M"),
                s.total,
                s.payment,
                s.payment_method,
                s.notes or "",
            )
            for s in sales
        ]

    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["ID", "Fecha", "Total", "Pago", "Método", "Notas"])
        writer.writerows(records)
    return len(records)


def export_inventory_csv(path: str) -> int:
    """Exporta el catálogo activo. `utf-8-sig` para que Excel no rompa acentos."""
    import csv

    from zyra.services.catalog_service import list_products

    rows = list_products()
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "Código",
                "Nombre",
                "Descripción",
                "Categoría",
                "Costo",
                "Venta",
                "Margen %",
                "Stock",
                "Stock mínimo",
            ]
        )
        for r in rows:
            writer.writerow(
                [
                    r.barcode,
                    r.name,
                    r.description,
                    r.category_name,
                    r.cost_price,
                    r.sale_price,
                    f"{r.margin_pct:.1f}",
                    r.stock,
                    r.stock_min,
                ]
            )
    return len(rows)
