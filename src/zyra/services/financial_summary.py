"""Consultas internas compartidas; la autorización pertenece al servicio público.

Ventas netas = ventas registradas − devoluciones por fecha de devolución.
Utilidad = ventas netas − costo histórico vendido + costo histórico devuelto.
Fiados son ventas; abonos y préstamos independientes no son ventas nuevas.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import func, select, union_all
from sqlalchemy.orm import Session

from zyra.data.database import session_scope
from zyra.data.models import Expense, Refund, RefundItem, Sale, SaleItem
from zyra.data.sqlmoney import line_amount, ratio, scale


def net_margin(profit: float, revenue: float) -> float | None:
    """Un saldo cero/negativo no es una base válida para un margen de ventas."""
    return profit / revenue * 100 if revenue > 0 else None


@contextmanager
def read_scope(existing: Session | None = None) -> Iterator[Session]:
    if existing is not None:
        yield existing
        return
    with session_scope() as db:
        if db.get_bind().dialect.name == "sqlite":
            # sqlite3 en modo legacy no abre transacción para SELECT.
            # BEGIN fija una instantánea WAL sin reservar al escritor.
            db.connection().exec_driver_sql("BEGIN")
        yield db


def period_totals(db: Session, start: dt.datetime, end: dt.datetime) -> dict[str, float]:
    gross, tickets, discounts = (
        db.query(func.coalesce(func.sum(Sale.total), 0), func.count(Sale.id), func.coalesce(func.sum(Sale.discount_amount), 0))
        .filter(Sale.date >= start, Sale.date < end)
        .one()
    )
    items, cost = (
        db.query(
            func.coalesce(func.sum(SaleItem.quantity), 0),
            func.coalesce(func.sum(line_amount(SaleItem.unit_cost, SaleItem.quantity)), 0),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .filter(Sale.date >= start, Sale.date < end)
        .one()
    )
    quantities = (
        select(
            RefundItem.refund_id.label("refund_id"),
            func.sum(RefundItem.quantity).label("quantity"),
        )
        .join(Refund, RefundItem.refund_id == Refund.id)
        .where(Refund.date >= start, Refund.date < end)
        .group_by(RefundItem.refund_id)
        .subquery()
    )
    refunded, refund_cost, refund_items = (
        db.query(
            func.coalesce(func.sum(Refund.total), 0),
            func.coalesce(func.sum(Refund.cost), 0),
            func.coalesce(func.sum(quantities.c.quantity), 0),
        )
        .outerjoin(quantities, quantities.c.refund_id == Refund.id)
        .filter(Refund.date >= start, Refund.date < end)
        .one()
    )
    expenses = (
        db.query(func.coalesce(func.sum(Expense.amount), 0))
        .filter(Expense.date >= start, Expense.date < end)
        .scalar()
    )
    revenue = float(gross) - float(refunded)
    unknown = unknown_cost_revenue(db, start, end)
    return {
        "revenue": revenue,
        # Ingresos de líneas SIN costo conocido (netos de sus devoluciones). Cuentan como venta, pero no como utilidad.
        "unknown_revenue": unknown,
        "known_revenue": revenue - unknown,
        "gross_revenue": float(gross),
        # Lo que se dejó de cobrar por descuentos (ya NO está en los ingresos).
        "discounts": float(discounts),
        "tickets": float(tickets),
        "items": float(items) - float(refund_items),
        "cost": float(cost),
        "refunds": float(refunded),
        "refunded_cost": float(refund_cost),
        # Utilidad CONOCIDA: sólo de las líneas con costo. Nunca se inventa la de las demás.
        "profit": revenue - unknown - float(cost) + float(refund_cost),
        "expenses": float(expenses),
    }


def unknown_cost_revenue(db: Session, start: dt.datetime, end: dt.datetime) -> float:
    """Ingresos netos del rango que vienen de líneas sin costo conocido (ventas menos sus devoluciones)."""
    m = product_movements(start, end)
    return float(db.query(func.coalesce(func.sum(m.c.revenue), 0)).filter(m.c.cost.is_(None)).scalar() or 0.0)


def unknown_cost_revenue_by_day(db: Session, start: dt.datetime, end: dt.datetime) -> dict[dt.date, float]:
    m = product_movements(start, end)
    day = func.date(m.c.date)
    rows = db.query(day, func.sum(m.c.revenue)).filter(m.c.cost.is_(None)).group_by(day).all()
    return {dt.date.fromisoformat(key): float(total or 0.0) for key, total in rows}


def cost_coverage_pct(revenue: float, unknown_revenue: float) -> float | None:
    """Qué parte de los ingresos tiene costo conocido (100 = toda la utilidad es real)."""
    return (revenue - unknown_revenue) / revenue * 100 if revenue > 0 else None


def refunds_by_day(
    db: Session, start: dt.datetime, end: dt.datetime
) -> dict[dt.date, tuple[float, float]]:
    day = func.date(Refund.date)
    rows = (
        db.query(day, func.sum(Refund.total), func.sum(Refund.cost))
        .filter(Refund.date >= start, Refund.date < end)
        .group_by(day)
        .all()
    )
    return {
        dt.date.fromisoformat(key): (float(total or 0), float(cost or 0))
        for key, total, cost in rows
    }


def revenue_movements(start: dt.datetime, end: dt.datetime):
    """Una fila por venta/devolución, sin multiplicar importes por sus renglones."""
    sales = select(
        Sale.date.label("date"),
        Sale.total.label("revenue"),
        Sale.payment_method.label("method"),
    ).where(Sale.date >= start, Sale.date < end)
    refunds = (
        select(
            Refund.date.label("date"),
            (-Refund.total).label("revenue"),
            Sale.payment_method.label("method"),
        )
        .join(Sale, Refund.sale_id == Sale.id)
        .where(Refund.date >= start, Refund.date < end)
    )
    return union_all(sales, refunds).subquery()


def product_movements(
    start: dt.datetime, end: dt.datetime, *, include_refunds: bool = True
):
    """Movimientos netos por producto; reparte descuentos del ticket proporcionalmente."""
    sale_lines = (
        select(
            SaleItem.sale_id.label("sale_id"), func.sum(SaleItem.subtotal).label("subtotal")
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .where(Sale.date >= start, Sale.date < end)
        .group_by(SaleItem.sale_id)
        .subquery()
    )
    sold_revenue = scale(SaleItem.subtotal, func.coalesce(ratio(Sale.total, sale_lines.c.subtotal), 0))
    sales = (
        select(
            Sale.date.label("date"),
            SaleItem.product_id.label("product_id"),
            SaleItem.quantity.label("quantity"),
            sold_revenue.label("revenue"),
            line_amount(SaleItem.unit_cost, SaleItem.quantity).label("cost"),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .join(sale_lines, sale_lines.c.sale_id == Sale.id)
        .where(Sale.date >= start, Sale.date < end)
    )
    if not include_refunds:
        return sales.subquery()
    refund_lines = (
        select(
            RefundItem.refund_id.label("refund_id"),
            func.sum(RefundItem.subtotal).label("subtotal"),
            func.sum(line_amount(RefundItem.unit_cost, RefundItem.quantity)).label("cost"),
        )
        .join(Refund, RefundItem.refund_id == Refund.id)
        .where(Refund.date >= start, Refund.date < end)
        .group_by(RefundItem.refund_id)
        .subquery()
    )
    returned_revenue = scale(RefundItem.subtotal, func.coalesce(ratio(Refund.total, refund_lines.c.subtotal), 0))
    returned_cost = scale(
        line_amount(RefundItem.unit_cost, RefundItem.quantity),
        func.coalesce(ratio(Refund.cost, refund_lines.c.cost), 0),
    )
    refunds = (
        select(
            Refund.date.label("date"),
            RefundItem.product_id.label("product_id"),
            (-RefundItem.quantity).label("quantity"),
            (-returned_revenue).label("revenue"),
            (-returned_cost).label("cost"),
        )
        .join(Refund, RefundItem.refund_id == Refund.id)
        .join(refund_lines, refund_lines.c.refund_id == Refund.id)
        .where(Refund.date >= start, Refund.date < end)
    )
    return union_all(sales, refunds).subquery()


#: Qué parte de los meses del período anterior debe tener ventas para que compararlo sea justo.
MIN_MONTH_COVERAGE = 0.8
#: Tolerancia al arranque: si el primer registro es de la primera semana del período anterior, se considera completo.
START_GRACE_DAYS = 7


def comparable_with_previous(db, window) -> bool:
    """¿Se puede comparar contra el período anterior sin engañar?

    No si la historia empieza DESPUÉS de que empezó ese período (un negocio que se migró a mitad de año no vendió "cero" antes: no
    hay registro), ni si le faltan meses enteros en medio. Comparar un año completo con uno incompleto da una caída falsa.
    """
    first = db.query(func.min(Sale.date)).scalar()
    if first is None:
        return False
    if first > window.previous_start + dt.timedelta(days=START_GRACE_DAYS):
        return False
    months = []  # meses calendario que caen por completo dentro del período anterior
    year, month = window.previous_start.year, window.previous_start.month
    while True:
        start = dt.datetime(year, month, 1)
        end = dt.datetime(year + (month == 12), month % 12 + 1, 1)
        if end > window.previous_end:
            break
        months.append((start, end))
        year, month = end.year, end.month
    if len(months) < 2:
        return True  # un día, una semana o un mes: basta con que hubiera registro desde el inicio
    con_ventas = sum(
        1 for start, end in months
        if db.query(func.count(Sale.id)).filter(Sale.date >= start, Sale.date < end).scalar()
    )
    return con_ventas / len(months) >= MIN_MONTH_COVERAGE
