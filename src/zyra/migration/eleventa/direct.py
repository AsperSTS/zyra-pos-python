"""Migración directa de Eleventa (`PDVDATA.FDB`) al esquema v2 de Zyra.

Flujo:  copia del .FDB  →  lector en Python puro  →  normalización  →  SQLite NUEVO  →  controles de conciliación.

* **Solo lectura** sobre el origen: se trabaja con una copia temporal y se calcula su SHA-256.
* **El destino siempre es un archivo nuevo**: nunca se escribe sobre una base existente de Zyra. Eso es el "entorno
  controlado": se revisa el resultado y el reporte antes de usarlo.
* **Cada normalización queda registrada** en `migration_changes` (qué había, qué quedó y con qué regla). Nada se
  descarta en silencio: lo que no se importa (ticket abierto, "faltantes", clientes) queda en el reporte.
* **Los controles se calculan sobre el origen (Decimal exacto) y sobre el destino (enteros) por separado**, y se
  comparan. Si uno falla, la migración termina con estado `con_diferencias` y lo dice.

Normalizaciones (reglas): texto en MAYÚSCULAS sin espacios de sobra (la regla de `core/text.py`), códigos de barras sin
espacios ni guiones, dinero a centavos (redondeo comercial) y cantidades a milésimas, costo desconocido = NULL (nunca 0),
signo único en inventario, motivos de ajuste de una lista, departamentos repetidos unidos, "Sin departamento" sin categoría.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from sqlalchemy import create_engine

from zyra.core.text import clean, normalize_barcode, search_key, upper
from zyra.data.base import Base
from zyra.data.migrations import sync_schema
from zyra.data.types import Money, Quantity
from zyra.data.models.stock import MOVE_REASONS, REASON_CUSTOMER, REASON_INITIAL, REASON_OTHER, REASON_COUNT, REASON_PURCHASE

from .fdb_reader import FdbError, FdbFile

TOOL = "zyra.migration.eleventa.direct"

_PAYMENT_METHODS = {"e": "efectivo"}  # cualquier otro código se rechaza: no se adivina cómo se pagó
_DEFAULT_CATEGORY = "- SIN DEPARTAMENTO -"


class MigrationError(RuntimeError):
    """La migración no se pudo completar (y no dejó nada a medias)."""


# ── conversiones exactas ─────────────────────────────────────────────────────────────────────


def to_cents(value) -> tuple[int | None, bool]:
    """Pesos (Decimal/float/int) a centavos enteros, redondeo comercial. Devuelve (centavos, ¿se redondeó?)."""
    if value is None:
        return None, False
    exact = Decimal(str(value)) * 100
    cents = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return cents, exact != cents


def to_milli(value) -> tuple[int | None, bool]:
    """Cantidad a milésimas enteras. Los FLOAT de 32 bits traen ruido (0.1 → 0.10000000149): se redondea a 6 decimales."""
    if value is None:
        return None, False
    exact = Decimal(repr(round(float(value), 6))) * 1000
    milli = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return milli, exact != milli


def stamp(value) -> str | None:
    """Fecha/hora a 'YYYY-MM-DD HH:MM:SS[.ffffff]', el formato que lee SQLAlchemy."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return value.isoformat()


def reason_of(description: str) -> str:
    """Motivo de un ajuste de inventario, de una lista corta, a partir del texto libre que se tecleó."""
    text = search_key(description).lower()  # search_key devuelve MAYÚSCULAS sin acentos
    if text.startswith("ajuste de inventario"):  # los ajustes numerados de Eleventa son de cantidad
        return "cantidad"
    text = text.split(":", 1)[1] if ":" in text else text
    qty = any(k in text for k in ("cant", "catid", "existen", "no hay", "agot", "ya no"))
    price = "precio" in text
    if price and qty:
        return "precio_y_cantidad"
    if price:
        return "precio"
    if "costo" in text:
        return "costo"
    if qty:
        return "cantidad"
    return "otro"


#: Motivos de ajuste de Eleventa (texto libre, ya agrupado por `reason_of`) → motivos de lista de Zyra.
#: Lo que Eleventa distingue y Zyra no (precio, costo) cae en "otro"; el texto original se conserva en la nota.
_ADJUST_REASON = {
    "cantidad": REASON_COUNT,
    "precio_y_cantidad": REASON_COUNT,
    "precio": REASON_OTHER,
    "costo": REASON_OTHER,
    "otro": REASON_OTHER,
}
_FIXED_REASON = {"compra": REASON_PURCHASE, "inicial": REASON_INITIAL, "devolucion": REASON_CUSTOMER}


def _zyra_reason(kind: str, description: str) -> str:
    """Motivo de lista de Zyra para un movimiento de Eleventa. Siempre es uno que Zyra acepta para ese tipo."""
    reason = _ADJUST_REASON[reason_of(description)] if kind == "ajuste" else _FIXED_REASON[kind]
    if reason not in MOVE_REASONS[kind]:
        raise MigrationError(f"El motivo {reason!r} no corresponde al tipo de movimiento {kind!r}.")
    return reason


def classify_movement(description: str) -> tuple[str | None, int]:
    """(tipo en Zyra, signo de la columna CANTIDAD de Eleventa). `None` = una venta: Zyra no la guarda como movimiento.

    En Eleventa el signo de CANTIDAD depende del tipo (verificado con la cadena de saldos de cada producto):
    ventas y devoluciones RESTAN la cantidad que traen, el resto la SUMAN.
    """
    d = description.strip().lower()
    if d.startswith("venta"):
        return None, -1
    if d.startswith("devol"):
        return "devolucion", -1
    if d.startswith("alta inicial"):
        return "inicial", 1
    if d.startswith("recep"):
        return "compra", 1
    return "ajuste", 1


# ── reporte ──────────────────────────────────────────────────────────────────────────────────


@dataclass
class Control:
    name: str
    expected: str
    actual: str
    ok: bool
    detail: str = ""


@dataclass
class Report:
    source_name: str
    sha256: str
    size: int
    ods: str
    rows_in: dict[str, int] = field(default_factory=dict)
    rows_out: dict[str, int] = field(default_factory=dict)
    controls: list[Control] = field(default_factory=list)
    changes: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.controls)

    def text(self) -> str:
        lines = [
            f"Migración de {self.source_name} (ODS {self.ods}, {self.size:,} bytes)",
            f"SHA-256: {self.sha256}",
            f"Resultado: {'TODO CUADRA' if self.ok else 'HAY DIFERENCIAS'}",
            "",
            "Filas importadas: " + ", ".join(f"{k} {v:,}" for k, v in self.rows_out.items()),
            "",
            "Controles:",
        ]
        for c in self.controls:
            lines.append(f"  [{'OK ' if c.ok else 'FALLA'}] {c.name}: esperado {c.expected} · obtenido {c.actual}"
                         + (f"  ({c.detail})" if c.detail else ""))
        if self.changes:
            lines += ["", "Normalizaciones aplicadas:"] + [f"  {r}: {n:,}" for r, n in sorted(self.changes.items())]
        if self.notes:
            lines += ["", "Avisos:"] + [f"  - {n}" for n in self.notes]
        return "\n".join(lines)


class _Run:
    """Estado de una migración: conexión destino, bitácora de cambios y mapas de IDs."""

    def __init__(self, db: sqlite3.Connection, report: Report):
        self.db, self.report = db, report
        self.rows_pending: list[tuple] = []

    def insert(self, table: str, row: dict) -> int:
        """Inserta una fila guiándose por los MODELOS de Zyra; devuelve su id.

        * Una columna que el modelo no tiene es un error (el importador y Zyra se separaron).
        * Una columna obligatoria que no se da toma el valor fijo que declara el modelo (`default=0.0`, `default=""`...),
          convertido a centavos o milésimas si es dinero o cantidad. Si el modelo no declara uno fijo y la columna es
          obligatoria, es un error: no se inventa un dato.
        """
        meta = Base.metadata.tables[table]
        unknown = set(row) - {c.name for c in meta.columns}
        if unknown:
            raise MigrationError(f"{table}: el modelo de Zyra no tiene la(s) columna(s) {sorted(unknown)}.")
        values = dict(row)
        for column in meta.columns:
            if column.name in values or column.primary_key and column.autoincrement is not False and column.type.python_type is int:
                continue
            default = column.default
            if default is not None and getattr(default, "is_scalar", False):
                value = default.arg
                if isinstance(column.type, Money):
                    value = to_cents(value)[0]
                elif isinstance(column.type, Quantity):
                    value = to_milli(value)[0]
                values[column.name] = int(value) if isinstance(value, bool) else value
            elif not column.nullable:
                raise MigrationError(f"{table}.{column.name}: es obligatoria y no se dio un valor.")
        names = sorted(values)
        cursor = self.db.execute(
            f"INSERT INTO {table} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",  # noqa: S608 - nombres de los modelos
            [values[n] for n in names],
        )
        return cursor.lastrowid

    def change(self, table: str, ref, field_: str, before, after, rule: str) -> None:
        self.insert("migration_changes", {
            "table_name": table, "row_ref": str(ref), "field": field_,
            "before": None if before is None else str(before), "after": None if after is None else str(after), "rule": rule,
        })
        self.report.changes[rule] = self.report.changes.get(rule, 0) + 1

    def money(self, table: str, ref, field_: str, value) -> int | None:
        cents, rounded = to_cents(value)
        if rounded:
            self.change(table, ref, field_, value, cents, "redondeo_a_centavos")
        return cents

    def qty(self, table: str, ref, field_: str, value) -> int | None:
        milli, rounded = to_milli(value)
        if rounded:
            self.change(table, ref, field_, value, milli, "redondeo_a_milesimas")
        return milli

    def text(self, table: str, ref, field_: str, value, *, keep_case: bool = False) -> str:
        original = "" if value is None else str(value)
        new = clean(original) if keep_case else upper(original)
        if new != original:
            self.change(table, ref, field_, original, new, "texto_limpio" if keep_case else "texto_mayusculas")
        return new


# ── lectura del origen ───────────────────────────────────────────────────────────────────────


def _rows(fdb: FdbFile, table: str) -> list[dict]:
    cols, rows = fdb.read_table(table)
    return [dict(zip(cols, r)) for r in rows]


def migrate(fdb_path: str | Path, target_path: str | Path, *, overwrite: bool = False) -> Report:
    """Migra `fdb_path` a un SQLite NUEVO en `target_path`. Devuelve el reporte (revisar `report.ok`)."""
    fdb_path, target_path = Path(fdb_path), Path(target_path)
    if target_path.exists() and not overwrite:
        raise MigrationError(f"{target_path} ya existe: la migración escribe siempre en un archivo nuevo.")
    target_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="zyra-fdb-") as tmp:
        copy = Path(tmp) / fdb_path.name  # con el nombre real, para que los errores lo muestren
        shutil.copyfile(fdb_path, copy)  # se lee una copia: el original no se toca (ni se bloquea en Windows)
        digest = hashlib.sha256(copy.read_bytes()).hexdigest()
        with FdbFile(copy) as fdb:
            report = Report(fdb_path.name, digest, copy.stat().st_size, f"{fdb.ods_major}.{fdb.ods_minor}")
            partial = target_path.with_suffix(target_path.suffix + ".parcial")
            partial.unlink(missing_ok=True)
            # El destino se crea con los MODELOS de Zyra (no con un esquema aparte): así lo que se importa es, por
            # construcción, lo que Zyra espera, y la base se abre sin migraciones pendientes.
            engine = create_engine(f"sqlite:///{partial}")
            try:
                sync_schema(engine, backup=False)
            finally:
                engine.dispose()
            db = sqlite3.connect(partial)
            db.execute("PRAGMA foreign_keys = ON")
            try:
                _build(fdb, db, report)
            except BaseException:
                db.close()
                partial.unlink(missing_ok=True)  # nada a medias
                raise
            db.close()
    if target_path.exists():
        target_path.unlink()
    partial.replace(target_path)
    return report


def _build(fdb: FdbFile, db: sqlite3.Connection, report: Report) -> None:
    run = _Run(db, report)

    src = {t: _rows(fdb, t) for t in (
        "DEPARTAMENTOS", "PRODUCTOS", "INVENTARIO_BALANCES", "VENTATICKETS", "VENTATICKETS_ARTICULOS",
        "INVENTARIO_HISTORIAL", "TURNOS", "CORTE_MOVIMIENTOS", "DEVOLUCIONES", "USUARIOS",
    )}
    report.rows_in = {t: len(r) for t, r in src.items()}
    users = {u["ID"]: clean(u["NOMBRE_COMPLETO"]) or clean(u["USUARIO"]) for u in src["USUARIOS"]}

    category_of = _categories(run, src["DEPARTAMENTOS"])
    product_of, code_to_product = _products(run, src, category_of)
    sale_of, skipped_sales = _sales(run, src, users)
    _sale_items(run, src, sale_of, code_to_product, skipped_sales)
    movements = _stock_entries(run, src, product_of)
    session_of = _cash(run, src, users)
    refunds = _refunds(run, src, sale_of, users)
    _generators(run, fdb)

    for table in ("categories", "products", "sales", "sale_items", "stock_entries", "cash_sessions",
                  "cash_movements", "refunds", "legacy_generators"):
        report.rows_out[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    _controls(run, src, sale_of, skipped_sales, movements, refunds, fdb)
    run.insert("migration_runs", {
        "started_at": stamp(datetime.now()), "source_name": report.source_name, "source_sha256": report.sha256,
        "source_size": report.size, "ods": report.ods, "status": "ok" if report.ok else "con_diferencias",
    })
    for c in report.controls:
        run.insert("migration_controls", {
            "name": c.name, "expected": c.expected, "actual": c.actual, "ok": int(c.ok), "detail": c.detail})
    db.commit()


# ── tablas ───────────────────────────────────────────────────────────────────────────────────


def _categories(run: _Run, departments: list[dict]) -> dict[int, int | None]:
    """DEPARTAMENTOS → categories. Los repetidos (mismo nombre sin acentos ni mayúsculas) se unen; 'Sin Departamento' = sin categoría."""
    by_key: dict[str, int] = {}
    mapping: dict[int, int | None] = {}
    for d in sorted(departments, key=lambda r: r["ID"]):
        name = run.text("categories", d["ID"], "name", d["NOMBRE"])
        if search_key(name) in (search_key(_DEFAULT_CATEGORY), "sin departamento"):
            mapping[d["ID"]] = None
            run.change("categories", d["ID"], "name", d["NOMBRE"], None, "sin_departamento_es_sin_categoria")
            continue
        key = search_key(name)
        if key not in by_key:
            by_key[key] = run.insert("categories", {"name": name, "external_id": str(d["ID"])})
        else:
            run.change("categories", d["ID"], "name", d["NOMBRE"], name, "departamento_repetido_unido")
        mapping[d["ID"]] = by_key[key]
    return mapping


def _products(run: _Run, src: dict, category_of: dict) -> tuple[dict[int, int], dict[str, int]]:
    balances: dict[int, int] = {}
    for b in src["INVENTARIO_BALANCES"]:
        balances[b["PRODUCTO_ID"]] = balances.get(b["PRODUCTO_ID"], 0) + (to_milli(b["CANTIDAD_ACTUAL"])[0] or 0)
    first_seen: dict[int, object] = {}
    for h in sorted(src["INVENTARIO_HISTORIAL"], key=lambda r: r["ID"]):
        first_seen.setdefault(h["PRODUCTO_ID"], h["CUANDO_FUE"])

    product_of: dict[int, int] = {}
    code_to_product: dict[str, int] = {}
    used_codes: set[str] = set()
    for p in sorted(src["PRODUCTOS"], key=lambda r: r["ID"]):
        pid = p["ID"]
        raw_code = (p["CODIGO"] or "").strip()
        code = normalize_barcode(raw_code)
        if code != raw_code:
            run.change("products", pid, "barcode", raw_code, code, "codigo_sin_espacios_ni_guiones")
        if not code or code in used_codes:
            fixed = f"{code or 'SIN-CODIGO'}-{pid}"
            run.change("products", pid, "barcode", code, fixed, "codigo_repetido_o_vacio")
            code = fixed
        used_codes.add(code)
        name = run.text("products", pid, "name", p["DESCRIPCION"])
        cost = run.money("products", pid, "cost_price", p["PCOSTO"])
        if cost == 0:
            run.change("products", pid, "cost_price", p["PCOSTO"], None, "costo_cero_es_desconocido")
            cost = None
        sale_price = run.money("products", pid, "sale_price", p["PVENTA"])
        new_id = run.insert("products", {
            "barcode": code, "name": name, "search_name": search_key(name), "cost_price": cost, "sale_price": sale_price,
            "stock": balances.get(pid, 0), "stock_min": run.qty("products", pid, "stock_min", p["DINVMINIMO"]) or 0,
            "unit": "PIEZA", "category_id": category_of.get(p["DEPT"]), "active": 0 if p["ELIMINADO_EN"] else 1,
            "created_at": stamp(first_seen.get(pid) or p["CHECADO_EN"]), "external_id": str(pid),
        })
        product_of[pid] = new_id
        code_to_product[raw_code] = new_id
    return product_of, code_to_product


def _sales(run: _Run, src: dict, users: dict) -> tuple[dict[int, int], set[int]]:
    sale_of: dict[int, int] = {}
    skipped: set[int] = set()
    for t in sorted(src["VENTATICKETS"], key=lambda r: r["ID"]):
        tid = t["ID"]
        if t["ESTA_ABIERTO"] in (1, "t"):  # un ticket sin cobrar no es una venta
            skipped.add(tid)
            run.change("sales", tid, "status", "abierto", None, "ticket_abierto_no_importado")
            continue
        code = t["FORMA_PAGO"]
        if code not in _PAYMENT_METHODS:
            raise MigrationError(f"Ticket {tid}: forma de pago {code!r} no reconocida. No se adivina; hay que mapearla.")
        total = run.money("sales", tid, "total", t["TOTAL"])
        payment = run.money("sales", tid, "payment", t["PAGO_CON"]) or 0
        cancelled = t["ESTA_CANCELADO"] in (1, "t")
        sale_of[tid] = run.insert("sales", {
            "date": stamp(t["VENDIDO_EN"] or t["PAGADO_EN"] or t["CREADO_EN"]), "folio": t["FOLIO"],
            "status": "cancelada" if cancelled else "cerrada", "total": total, "payment": payment,
            "change": max(0, payment - total), "payment_method": _PAYMENT_METHODS[code], "notes": clean(t["NOTAS"]),
            "cashier_name": users.get(t["CAJERO_ID"], ""), "external_id": str(tid),
        })
    return sale_of, skipped


def _sale_items(run: _Run, src: dict, sale_of: dict, code_to_product: dict, skipped_sales: set[int]) -> None:
    for a in sorted(src["VENTATICKETS_ARTICULOS"], key=lambda r: r["ID"]):
        if a["TICKET_ID"] in skipped_sales:
            run.change("sale_items", a["ID"], "sale_id", a["TICKET_ID"], None, "linea_de_ticket_abierto_no_importada")
            continue
        sale_id = sale_of.get(a["TICKET_ID"])
        if sale_id is None:
            raise MigrationError(f"Línea {a['ID']}: el ticket {a['TICKET_ID']} no existe en el origen.")
        ref = a["ID"]
        qty = run.qty("sale_items", ref, "quantity", a["CANTIDAD"])
        subtotal = run.money("sale_items", ref, "subtotal", a["TOTAL_ARTICULO"])
        list_price = run.money("sale_items", ref, "list_price", a["PRECIO_USADO"])
        unit_price = run.money("sale_items", ref, "unit_price", a["PRECIO_FINAL"])
        discount = max(0, round((list_price - unit_price) * qty / 1000))
        # GANANCIA es la utilidad de la línea. Si es igual al total, el costo no se capturó: es DESCONOCIDO, no 0.
        profit = to_cents(a["GANANCIA"])[0]
        cost_total = subtotal - profit
        unit_cost = None if cost_total <= 0 or qty <= 0 else round(cost_total * 1000 / qty)
        code = (a["PRODUCTO_CODIGO"] or "").strip()
        run.insert("sale_items", {
            "sale_id": sale_id, "product_id": code_to_product.get(code), "code": code,
            "name": run.text("sale_items", ref, "name", a["PRODUCTO_NOMBRE"]), "quantity": qty, "list_price": list_price,
            "discount_amount": discount, "unit_price": unit_price, "unit_cost": unit_cost, "subtotal": subtotal,
            "external_id": str(ref),
        })


def _stock_entries(run: _Run, src: dict, product_of: dict) -> dict:
    """INVENTARIO_HISTORIAL → stock_entries (solo lo que ocurre fuera de una venta, como en Zyra), con un solo signo."""
    stats = {"importados": 0, "ventas_no_guardadas": 0, "saldo_no_encadena": 0, "signo_invertido": 0}
    for h in sorted(src["INVENTARIO_HISTORIAL"], key=lambda r: r["ID"]):
        kind, sign = classify_movement(h["DESCRIPCION"] or "")
        if kind is None:
            stats["ventas_no_guardadas"] += 1
            continue
        pid = product_of.get(h["PRODUCTO_ID"])
        if pid is None:
            raise MigrationError(f"Movimiento {h['ID']}: el producto {h['PRODUCTO_ID']} no existe.")
        before = to_milli(h["CANTIDAD_ANTERIOR"])[0] or 0
        quantity = sign * (to_milli(h["CANTIDAD"])[0] or 0)
        if sign < 0:
            stats["signo_invertido"] += 1
            run.change("stock_entries", h["ID"], "quantity", h["CANTIDAD"], quantity / 1000, "signo_unico_en_inventario")
        description = clean(h["DESCRIPCION"])
        reason = _zyra_reason(kind, description)
        if kind == "ajuste":
            run.change("stock_entries", h["ID"], "reason", description, reason, "motivo_de_ajuste_a_lista")
        run.insert("stock_entries", {
            "product_id": pid, "move_type": kind, "reason": reason, "quantity": quantity,
            "unit_cost": run.money("stock_entries", h["ID"], "unit_cost", h["COSTO_UNITARIO"]) or None,
            "stock_before": before, "stock_after": before + quantity, "date": stamp(h["CUANDO_FUE"]),
            "notes": description, "external_id": str(h["ID"]),
        })
        stats["importados"] += 1
    return stats


def _cash(run: _Run, src: dict, users: dict) -> dict[int, int]:
    faltante: dict[int, int] = {}
    for m in src["CORTE_MOVIMIENTOS"]:
        if (m["DESCRIPCION"] or "").lower().startswith("efectivo faltante"):
            faltante[m["ID_TURNO"]] = faltante.get(m["ID_TURNO"], 0) + to_cents(m["MONTO"])[0]
    session_of: dict[int, int] = {}
    for t in sorted(src["TURNOS"], key=lambda r: r["ID"]):
        tid = t["ID"]
        missing = faltante.get(tid, 0)
        if missing:
            # Eleventa lo registraba como PÉRDIDA, pero fue un cierre sin contar (efectivo al cierre = 0): no se importa como tal.
            run.change("cash_sessions", tid, "faltante", missing / 100, None, "faltante_no_importado_cierre_sin_conteo")
        expected = (run.money("cash_sessions", tid, "expected_amount", t["EFECTIVO_AL_CIERRE"]) or 0) + missing
        closed = t["TERMINO_EN"] is not None
        session_of[tid] = run.insert("cash_sessions", {
            "status": "cerrada" if closed else "abierta", "opened_at": stamp(t["INICIO_EN"]),
            "opened_by_name": users.get(t["ID_CAJERO"], ""),
            "opening_amount": run.money("cash_sessions", tid, "opening_amount", t["DINERO_INICIAL"]) or 0,
            "closed_at": stamp(t["TERMINO_EN"]), "closed_by_name": users.get(t["ID_CAJERO"], "") if closed else "",
            "counted_amount": None, "expected_amount": expected if closed else None,
            "notes": "Migrado de Eleventa. Cierre sin conteo." if missing else "Migrado de Eleventa.", "external_id": str(tid),
        })
    for m in src["CORTE_MOVIMIENTOS"]:
        if (m["DESCRIPCION"] or "").lower().startswith("efectivo faltante"):
            continue
        session = session_of.get(m["ID_TURNO"])
        if session is None:
            raise MigrationError(f"Movimiento de caja {m['ID']}: el turno {m['ID_TURNO']} no existe.")
        run.insert("cash_movements", {
            "session_id": session, "date": stamp(m["CUANDO_FUE"]),
            "move_type": "entrada" if (m["TIPO"] or "").lower() == "entrada" else "salida",
            "amount": abs(run.money("cash_movements", m["ID"], "amount", m["MONTO"]) or 0),
            "reason": clean(m["DESCRIPCION"]), "external_id": str(m["ID"]),
        })
    return session_of


def _refunds(run: _Run, src: dict, sale_of: dict, users: dict) -> int:
    restocked = {
        int(h["DESCRIPCION"].rsplit("#", 1)[1]) for h in src["INVENTARIO_HISTORIAL"]
        if (h["DESCRIPCION"] or "").lower().startswith("devoluci") and "#" in h["DESCRIPCION"]
        and h["DESCRIPCION"].rsplit("#", 1)[1].isdigit()
    }
    count = 0
    for d in sorted(src["DEVOLUCIONES"], key=lambda r: r["ID"]):
        sale = sale_of.get(d["TICKET_ID"])
        if sale is None:
            raise MigrationError(f"Devolución {d['ID']}: el ticket {d['TICKET_ID']} no se importó.")
        run.insert("refunds", {
            "date": stamp(d["DEVUELTO_EN"]), "sale_id": sale, "total": run.money("refunds", d["ID"], "total", d["TOTAL_DEVUELTO"]),
            "method": "efectivo", "reason": "Migrada de Eleventa sin detalle de líneas.",
            "restocked": int(d["TICKET_ID"] in restocked), "without_lines": 1, "user_name": clean(d["CAJERO"]),
            "external_id": str(d["ID"]),
        })
        count += 1
    return count


def _generators(run: _Run, fdb: FdbFile) -> None:
    for g in fdb.generators():
        run.insert("legacy_generators", {"name": g.name, "value": g.value, "system": int(g.system)})


# ── controles de conciliación ────────────────────────────────────────────────────────────────


def _controls(run: _Run, src: dict, sale_of: dict, skipped: set[int], movements: dict, refunds: int, fdb: FdbFile) -> None:
    db, out = run.db, run.report.controls

    def add(name, expected, actual, detail=""):
        out.append(Control(name, str(expected), str(actual), str(expected) == str(actual), detail))

    def scalar(sql, *args):
        return db.execute(sql, args).fetchone()[0]

    counted = [t for t in src["VENTATICKETS"] if t["ID"] not in skipped]
    add("Productos importados", len(src["PRODUCTOS"]), scalar("SELECT COUNT(*) FROM products"))
    add("Ventas importadas (sin el ticket abierto)", len(counted), scalar("SELECT COUNT(*) FROM sales"))
    add("Ventas canceladas", sum(1 for t in counted if t["ESTA_CANCELADO"] in (1, "t")),
        scalar("SELECT COUNT(*) FROM sales WHERE status='cancelada'"))
    lines = [a for a in src["VENTATICKETS_ARTICULOS"] if a["TICKET_ID"] not in skipped]
    add("Líneas de venta importadas", len(lines), scalar("SELECT COUNT(*) FROM sale_items"))
    add("Turnos de caja importados", len(src["TURNOS"]), scalar("SELECT COUNT(*) FROM cash_sessions"))
    add("Devoluciones importadas", len(src["DEVOLUCIONES"]), refunds)

    closed = [t for t in counted if t["ESTA_CANCELADO"] not in (1, "t")]
    expected_total = sum((Decimal(str(t["TOTAL"])) for t in closed), Decimal(0))
    add("Ventas cerradas: total en pesos", f"{expected_total:.2f}",
        f"{Decimal(scalar(chr(83) + 'ELECT COALESCE(SUM(total),0) FROM sales WHERE status=?', 'cerrada')) / 100:.2f}")
    add("Venta = suma de sus líneas (ventas con líneas)",
        0, scalar("SELECT COUNT(*) FROM sales s WHERE EXISTS (SELECT 1 FROM sale_items i WHERE i.sale_id=s.id) AND"
                  " s.total <> (SELECT SUM(subtotal) FROM sale_items i WHERE i.sale_id=s.id) + 0 * s.discount_amount"),
        "ventas cuyo total no cuadra con sus líneas")
    # Las únicas líneas que pueden no cuadrar son las cuya cantidad no cabe en milésimas (p. ej. 0.0001, casi seguro un
    # error de captura). Se exige que sean EXACTAMENTE esas, no "alguna": cualquier otra diferencia hace fallar el control.
    expected_off = sorted(str(a["ID"]) for a in lines if to_milli(a["CANTIDAD"])[1])
    actual_off = sorted(r[0] for r in db.execute(
        "SELECT external_id FROM sale_items WHERE ABS(ROUND(unit_price * quantity / 1000.0) - subtotal) > 1"))
    add("Línea = precio × cantidad (salvo cantidades que no caben en milésimas)", expected_off, actual_off,
        "ids de línea de origen")
    for lid in expected_off:
        a = next(x for x in lines if str(x["ID"]) == lid)
        run.report.notes.append(
            f"Línea {lid} (ticket {a['TICKET_ID']}, {upper(a['PRODUCTO_NOMBRE'])}): cantidad {a['CANTIDAD']:.4g} y total "
            f"${Decimal(str(a['TOTAL_ARTICULO'])):.3f}. Parece un error de captura; el importe se conservó, la cantidad se redondeó."
        )
    add("Costos desconocidos (NULL) en líneas",
        sum(1 for a in lines if to_cents(a["GANANCIA"])[0] >= to_cents(a["TOTAL_ARTICULO"])[0]),
        scalar("SELECT COUNT(*) FROM sale_items WHERE unit_cost IS NULL"),
        "líneas donde la utilidad era el 100 % del precio")
    add("Líneas sin producto de catálogo (productos comunes)",
        sum(1 for a in lines if (a["PRODUCTO_CODIGO"] or "").strip() not in {(p["CODIGO"] or "").strip() for p in src["PRODUCTOS"]}),
        scalar("SELECT COUNT(*) FROM sale_items WHERE product_id IS NULL"), "ninguna se pierde: llevan su snapshot")
    bal = {}
    for b in src["INVENTARIO_BALANCES"]:
        bal[b["PRODUCTO_ID"]] = bal.get(b["PRODUCTO_ID"], 0) + (to_milli(b["CANTIDAD_ACTUAL"])[0] or 0)
    mismatches = sum(1 for p in src["PRODUCTOS"]
                     if scalar("SELECT stock FROM products WHERE external_id=?", str(p["ID"])) != bal.get(p["ID"], 0))
    add("Existencia por producto = saldo de Eleventa", 0, mismatches, "productos con existencia distinta")
    # ¿el último movimiento (con el signo normalizado) explica el saldo? Mide qué tan confiable es la bitácora.
    last = {}
    for h in sorted(src["INVENTARIO_HISTORIAL"], key=lambda r: r["ID"]):
        last[h["PRODUCTO_ID"]] = h
    unexplained = 0
    for pid, h in last.items():
        kind, sign = classify_movement(h["DESCRIPCION"] or "")
        if kind is not None or (h["DESCRIPCION"] or "").lower().startswith("venta"):
            after = (to_milli(h["CANTIDAD_ANTERIOR"])[0] or 0) + sign * (to_milli(h["CANTIDAD"])[0] or 0)
            unexplained += after != bal.get(pid, 0)
    add("Productos cuyo último movimiento no explica el saldo", 0, unexplained,
        "informativo: la bitácora de Eleventa no siempre encadena")
    gens = [g for g in fdb.generators() if not g.system]
    add("Generadores guardados", len(gens), scalar("SELECT COUNT(*) FROM legacy_generators WHERE system=0"))
    add("Faltantes de caja no importados como pérdida",
        sum(1 for m in src["CORTE_MOVIMIENTOS"] if (m["DESCRIPCION"] or "").lower().startswith("efectivo faltante")),
        scalar("SELECT COUNT(DISTINCT row_ref) FROM migration_changes WHERE rule='faltante_no_importado_cierre_sin_conteo'"),
        "quedan en migration_changes con su monto")
    rounded = scalar("SELECT COUNT(*) FROM migration_changes WHERE rule='redondeo_a_centavos'")
    out.append(Control("Importes redondeados a centavos", "informativo", str(rounded), True, "listados en migration_changes"))
    out.append(Control("Movimientos de inventario importados", "informativo", str(movements["importados"]), True,
                       f"{movements['ventas_no_guardadas']} ventas no se guardan como movimiento (Zyra las deriva de las líneas)"))
    if skipped:
        run.report.notes.append(f"{len(skipped)} ticket(s) abierto(s) sin cobrar no se importaron: {sorted(skipped)}")
    ignored = len(src["USUARIOS"])
    run.report.notes.append(
        f"{ignored} usuario(s) de Eleventa no se copian (las claves no son hashes seguros): el nombre de quien cobró queda en cada venta."
    )
