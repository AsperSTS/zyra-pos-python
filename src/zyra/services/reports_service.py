"""Reportes por rango de fechas y exportaciones a CSV.

## Qué cambió

- **Sin pandas.** Sólo se usaba aquí para agrupar ventas por día; eran ~100 MB
  extra en el ejecutable y medio segundo más de arranque. Ahora agrupa SQLite
  (una fila por día) y Python arma las semanas y los meses.
- **No hay huecos.** Un día sin ventas antes no salía en la gráfica: el lunes
  quedaba pegado al miércoles y parecía que el martes no existía. Ahora cada
  día, semana o mes del rango aparece, aunque sea en cero.
- **Etiquetas en español y sin ambigüedad.** `Sem 01` podía ser la primera
  semana de cualquier año y `Sep 2026` salía en inglés. Ahora la semana se
  llama por su lunes (`14 sep`) y el mes por su nombre (`sep 2026`).
- **Contra qué comparar.** Cada total trae su valor del período anterior de la
  misma duración: "30 días" se compara con los 30 días previos.
- **Permisos.** Un cajero no ve utilidades en el dashboard, pero Reportes se
  las enseñaba completas. Ahora el servicio exige `ver_reportes`.
"""

from __future__ import annotations

import csv
import datetime as _dt
from dataclasses import dataclass, field

from sqlalchemy import func

from zyra.core.formatting import MONTHS_SHORT_ES, fmt_date_short, pct_change
from zyra.core.periods import PeriodWindow, date_window
from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Sale, SaleItem, User
from zyra.data.sqlmoney import line_amount
from zyra.services import auth_service
from zyra.services.dashboard_service import (
    PAYMENT_LABELS,
    Metric,
    PaymentShare,
    ProductRank,
    payment_breakdown,
    period_totals,
    top_products,
)
from zyra.services.financial_summary import (
    comparable_with_previous,
    cost_coverage_pct,
    net_margin,
    read_scope,
    refunds_by_day,
    unknown_cost_revenue_by_day,
)

GROUP_DAY = "dia"
GROUP_WEEK = "semana"
GROUP_MONTH = "mes"
GROUP_LABELS = {GROUP_DAY: "Por día", GROUP_WEEK: "Por semana", GROUP_MONTH: "Por mes"}

PRESET_TODAY = "hoy"
PRESET_7_DAYS = "7d"
PRESET_30_DAYS = "30d"
PRESET_THIS_MONTH = "mes"
PRESET_LAST_MONTH = "mes_pasado"
PRESET_THIS_YEAR = "anio"
PRESET_LABELS = {
    PRESET_TODAY: "Hoy",
    PRESET_7_DAYS: "7 días",
    PRESET_30_DAYS: "30 días",
    PRESET_THIS_MONTH: "Este mes",
    PRESET_LAST_MONTH: "Mes pasado",
    PRESET_THIS_YEAR: "Este año",
}

#: Hasta cuántos días se agrupa por día sin que la gráfica sea una pared.
MAX_DAYS_BY_DAY = 45
#: Hasta cuántos días se agrupa por semana; más allá, por mes.
MAX_DAYS_BY_WEEK = 190


# ── DTOs ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ReportRow(Serializable):
    """Un día, una semana o un mes del reporte."""

    label: str
    start: _dt.date
    end: _dt.date
    tickets: int = 0
    revenue: float = 0.0
    cost: float = 0.0
    #: Devoluciones de este tramo (por su fecha de devolución, no la de venta).
    refunded: float = 0.0
    refunded_cost: float = 0.0
    #: Ingresos netos de líneas sin costo conocido: son venta, pero no se cuentan como utilidad.
    unknown_revenue: float = 0.0

    @property
    def net_revenue(self) -> float:
        """Lo que de verdad quedó: lo cobrado menos lo devuelto."""
        return self.revenue - self.refunded

    @property
    def profit(self) -> float:
        """Utilidad CONOCIDA: sólo de lo vendido con costo."""
        return self.net_revenue - self.unknown_revenue - (self.cost - self.refunded_cost)

    @property
    def margin_pct(self) -> float | None:
        return net_margin(self.profit, self.net_revenue - self.unknown_revenue)


@dataclass(frozen=True)
class SalesReport(Serializable):
    date_from: _dt.date
    date_to: _dt.date
    group: str
    previous_from: _dt.date
    previous_to: _dt.date
    revenue: Metric
    tickets: Metric
    avg_ticket: Metric
    profit: Metric
    #: Gastos registrados en el rango. Utilidad menos esto = lo que quedó.
    expenses: float = 0.0
    #: Devoluciones del rango. Ya están restadas de `revenue` y `profit`.
    refunds: float = 0.0
    #: Ingresos del rango cuyo costo no se conoce. La utilidad de arriba NO los incluye.
    unknown_revenue: float = 0.0
    rows: list[ReportRow] = field(default_factory=list)
    top_products: list[ProductRank] = field(default_factory=list)
    payments: list[PaymentShare] = field(default_factory=list)
    window: PeriodWindow | None = None

    @property
    def is_empty(self) -> bool:
        return not self.tickets.value and not self.refunds

    @property
    def margin_pct(self) -> float | None:
        return net_margin(self.profit.value, self.revenue.value - self.unknown_revenue)

    @property
    def cost_coverage_pct(self) -> float | None:
        """% de los ingresos con costo conocido; menos de 100 = la utilidad es sólo de una parte de las ventas."""
        return cost_coverage_pct(self.revenue.value, self.unknown_revenue)

    @property
    def gross_revenue(self) -> float:
        """Lo cobrado antes de restar devoluciones."""
        return self.revenue.value + self.refunds

    @property
    def net(self) -> float:
        return self.profit.value - self.expenses

    @property
    def best_row(self) -> ReportRow | None:
        """El día (o semana, o mes) que más vendió, ya restadas devoluciones."""
        con_ventas = [row for row in self.rows if row.net_revenue > 0]
        return max(con_ventas, key=lambda row: row.net_revenue) if con_ventas else None

    @property
    def days(self) -> int:
        return (self.date_to - self.date_from).days + 1


# ── Rangos ───────────────────────────────────────────────────────────────


def range_for(preset: str, today: _dt.date | None = None) -> tuple[_dt.date, _dt.date]:
    """Las fechas de un atajo de rango ("30 días", "mes pasado"…)."""
    today = today or _dt.date.today()
    if preset == PRESET_TODAY:
        return today, today
    if preset == PRESET_7_DAYS:
        return today - _dt.timedelta(days=6), today
    if preset == PRESET_THIS_MONTH:
        return today.replace(day=1), today
    if preset == PRESET_LAST_MONTH:
        last_day = today.replace(day=1) - _dt.timedelta(days=1)
        return last_day.replace(day=1), last_day
    if preset == PRESET_THIS_YEAR:
        return today.replace(month=1, day=1), today
    return today - _dt.timedelta(days=29), today


def suggested_group(date_from: _dt.date, date_to: _dt.date) -> str:
    """La agrupación que deja una gráfica legible para ese rango."""
    days = (date_to - date_from).days + 1
    if days <= MAX_DAYS_BY_DAY:
        return GROUP_DAY
    if days <= MAX_DAYS_BY_WEEK:
        return GROUP_WEEK
    return GROUP_MONTH


def _normalize(date_from: _dt.date, date_to: _dt.date) -> tuple[_dt.date, _dt.date]:
    return (date_to, date_from) if date_from > date_to else (date_from, date_to)


def _buckets(date_from: _dt.date, date_to: _dt.date, group: str) -> list[tuple[str, _dt.date, _dt.date]]:
    """Los tramos del rango, todos, tengan ventas o no."""
    buckets: list[tuple[str, _dt.date, _dt.date]] = []
    if group == GROUP_MONTH:
        cursor = date_from.replace(day=1)
        while cursor <= date_to:
            following = (cursor.replace(day=28) + _dt.timedelta(days=4)).replace(day=1)
            label = f"{MONTHS_SHORT_ES[cursor.month - 1]} {cursor.year}"
            buckets.append((label, max(cursor, date_from), min(following - _dt.timedelta(days=1), date_to)))
            cursor = following
    elif group == GROUP_WEEK:
        cursor = date_from - _dt.timedelta(days=date_from.weekday())  # lunes
        while cursor <= date_to:
            sunday = cursor + _dt.timedelta(days=6)
            buckets.append((fmt_date_short(cursor), max(cursor, date_from), min(sunday, date_to)))
            cursor += _dt.timedelta(days=7)
    else:
        cursor = date_from
        while cursor <= date_to:
            buckets.append((fmt_date_short(cursor), cursor, cursor))
            cursor += _dt.timedelta(days=1)
    return buckets


# ── Reporte ──────────────────────────────────────────────────────────────


def build(date_from: _dt.date, date_to: _dt.date, group: str | None = None, *,
          now: _dt.datetime | None = None, preset: str | None = None,
          db=None, _window: PeriodWindow | None = None) -> SalesReport:
    """El reporte del rango, con su comparación contra el período anterior."""
    auth_service.require("ver_reportes")
    if type(date_from) is not _dt.date or type(date_to) is not _dt.date:
        raise ValueError("Elija fechas válidas para el reporte.")
    date_from, date_to = _normalize(date_from, date_to)
    group = group if group in GROUP_LABELS else suggested_group(date_from, date_to)

    calendar_period = {PRESET_TODAY: "hoy", PRESET_THIS_MONTH: "mes", PRESET_THIS_YEAR: "anio"}.get(preset)
    window = _window or date_window(date_from, date_to, now=now, calendar_period=calendar_period)
    start, end = window.start, window.end
    previous_start, previous_end = window.previous_start, window.previous_end
    previous_from = previous_start.date()
    previous_to = (previous_end - _dt.timedelta(microseconds=1)).date() if previous_end > previous_start else previous_from

    with read_scope(db) as db:
        daily = _daily_rows(db, start, end)
        current = period_totals(db, start, end)
        previous = period_totals(db, previous_start, previous_end)
        comparable = comparable_with_previous(db, window)
        ranking = top_products(db, start, end, with_profit=True, limit=8)
        payments = payment_breakdown(db, start, end)
        refunds_daily = refunds_by_day(db, start, end)
        unknown_daily = unknown_cost_revenue_by_day(db, start, end)

    rows = []
    for label, bucket_from, bucket_to in _buckets(date_from, date_to, group):
        tickets = revenue = cost = refunded = refunded_cost = unknown = 0.0
        day = bucket_from
        while day <= bucket_to:
            day_tickets, day_revenue, day_cost = daily.get(day, (0, 0.0, 0.0))
            tickets += day_tickets
            revenue += day_revenue
            cost += day_cost
            day_refund, day_refund_cost = refunds_daily.get(day, (0.0, 0.0))
            refunded += day_refund
            refunded_cost += day_refund_cost
            unknown += unknown_daily.get(day, 0.0)
            day += _dt.timedelta(days=1)
        rows.append(
            ReportRow(label, bucket_from, bucket_to, int(tickets), revenue, cost, refunded, refunded_cost, unknown)
        )

    def avg(totals: dict[str, float]) -> float:
        return totals["revenue"] / totals["tickets"] if totals["tickets"] else 0.0

    return SalesReport(
        date_from=date_from,
        date_to=date_to,
        group=group,
        previous_from=previous_from,
        previous_to=previous_to,
        revenue=_metric(current["revenue"], previous["revenue"], comparable),
        tickets=_metric(current["tickets"], previous["tickets"], comparable),
        avg_ticket=_metric(avg(current), avg(previous), comparable),
        profit=_metric(current["profit"], previous["profit"], comparable),
        expenses=current["expenses"],
        refunds=current["refunds"],
        unknown_revenue=current["unknown_revenue"],
        rows=rows,
        top_products=ranking,
        payments=payments,
        window=window,
    )


def _metric(current: float, previous: float, comparable: bool = True) -> Metric:
    return Metric(value=float(current), previous=float(previous), change_pct=pct_change(current, previous) if comparable else None)


def _daily_rows(db, start: _dt.datetime, end: _dt.datetime) -> dict[_dt.date, tuple[int, float, float]]:
    """Tickets, ingreso y costo por día. Dos consultas para todo el rango.

    La utilidad es *total cobrado − costo*: así los descuentos del ticket
    cuentan. El costo sale de `SaleItem.unit_cost`, congelado al vender, para
    que los reportes de meses pasados no cambien cuando sube un proveedor.
    """
    day = func.date(Sale.date)
    sales = (
        db.query(day, func.count(Sale.id), func.coalesce(func.sum(Sale.total), 0.0))
        .filter(Sale.date >= start, Sale.date < end)
        .group_by(day)
        .all()
    )
    costs = dict(
        db.query(day, func.coalesce(func.sum(line_amount(SaleItem.unit_cost, SaleItem.quantity)), 0.0))
        .join(Sale, SaleItem.sale_id == Sale.id)
        .filter(Sale.date >= start, Sale.date < end)
        .group_by(day)
        .all()
    )
    return {
        _dt.date.fromisoformat(key): (int(tickets), float(revenue or 0.0), float(costs.get(key) or 0.0))
        for key, tickets, revenue in sales
    }


# ── Exportaciones ────────────────────────────────────────────────────────


def export_sales_csv(path: str, date_from: _dt.date, date_to: _dt.date) -> int:
    """Una fila por venta, lista para Excel. Devuelve cuántas escribió.

    `utf-8-sig` para que Excel en Windows no rompa los acentos.
    """
    auth_service.require("ver_reportes")
    date_from, date_to = _normalize(date_from, date_to)
    window = date_window(date_from, date_to)
    start, end = window.start, window.end

    with session_scope() as db:
        cost = func.coalesce(func.sum(line_amount(SaleItem.unit_cost, SaleItem.quantity)), 0.0)
        pieces = func.coalesce(func.sum(SaleItem.quantity), 0.0)
        rows = (
            db.query(Sale.id, Sale.date, Sale.total, Sale.payment_method, Sale.notes, User.name, pieces, cost)
            .outerjoin(SaleItem, SaleItem.sale_id == Sale.id)
            .outerjoin(User, User.id == Sale.user_id)
            .filter(Sale.date >= start, Sale.date < end)
            .group_by(Sale.id)
            .order_by(Sale.date)
            .all()
        )

    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["Folio", "Fecha", "Hora", "Cajero", "Forma de pago", "Piezas", "Total", "Costo", "Utilidad", "Notas"]
        )
        for sale_id, date, total, method, notes, user, qty, sale_cost in rows:
            writer.writerow(
                [
                    sale_id,
                    f"{date:%Y-%m-%d}",
                    f"{date:%H:%M}",
                    (user or "").title(),
                    PAYMENT_LABELS.get(method, (method or "").capitalize()),
                    f"{qty:g}",
                    f"{total:.2f}",
                    f"{sale_cost:.2f}",
                    f"{total - sale_cost:.2f}",
                    notes or "",
                ]
            )
    return len(rows)


def export_inventory_csv(path: str) -> int:
    """Exporta el catálogo activo."""
    from zyra.services.catalog_service import list_products

    rows = list_products()
    with open(path, "w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["Código", "Nombre", "Descripción", "Categoría", "Costo", "Venta", "Margen %", "Stock", "Stock mínimo"]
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
