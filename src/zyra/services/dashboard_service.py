"""Datos del dashboard, en una sola llamada.

## Comparaciones justas

El dashboard anterior comparaba **el día de hoy a medias contra ayer
completo**. A las 9 de la mañana, con dos ventas, decía "↓ 100%" en rojo. Todos
los días. Una alarma que suena siempre enseña a ignorar las alarmas.

Aquí cada período se compara contra **el mismo tramo de tiempo** del período
anterior:

| Período | A las 11:00 del jueves compara… |
|---|---|
| Hoy | hoy 00:00–11:00 contra ayer 00:00–11:00 |
| Semana | lun 00:00 → jue 11:00 contra la semana pasada, mismo tramo |
| Mes | día 1 → hoy 11:00 contra el mes pasado, mismo tramo |
| Año | 1 de enero → hoy contra el año pasado, mismo tramo |

Y si el período anterior no tuvo ventas, **no se enseña tendencia** en vez de
inventar un "+100%".

## Una sola llamada

`load(period)` devuelve todo lo que la pantalla necesita en un `DashboardData`.
La vista no arma consultas ni combina servicios. Además, como todo es
`Serializable`, esto es exactamente lo que devolvería un endpoint
`GET /dashboard?periodo=semana` el día que haya app de celular.

## La utilidad no es para todos

Ventas y tickets los ve cualquiera. **Utilidad y margen sólo quien tiene
`ver_reportes`**: saber cuánto gana el negocio por pieza no es información para
todo el que atiende la caja. Para los demás esos campos vienen en `None` y la
pantalla no los dibuja.
"""

from __future__ import annotations

import calendar
import datetime as _dt
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import Integer, cast, func

from zyra.core.formatting import (
    DAYS_SHORT_ES,
    MONTHS_SHORT_ES,
    pct_change,
)
from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Category, Product, Sale, SaleItem, User
from zyra.data.models.sales import PAYMENT_CASH, PAYMENT_CREDIT

PERIOD_TODAY = "hoy"
PERIOD_WEEK = "semana"
PERIOD_MONTH = "mes"
PERIOD_YEAR = "anio"

PERIOD_LABELS = {
    PERIOD_TODAY: "Hoy",
    PERIOD_WEEK: "Semana",
    PERIOD_MONTH: "Mes",
    PERIOD_YEAR: "Año",
}

#: Cómo se nombra el período anterior en el texto de la tendencia.
PREVIOUS_LABELS = {
    PERIOD_TODAY: "vs. ayer a esta hora",
    PERIOD_WEEK: "vs. la semana pasada",
    PERIOD_MONTH: "vs. el mes pasado",
    PERIOD_YEAR: "vs. el año pasado",
}

PAYMENT_LABELS = {
    PAYMENT_CASH: "Efectivo",
    "tarjeta": "Tarjeta",
    "transferencia": "Transferencia",
    PAYMENT_CREDIT: "Fiado",
}

#: Cuántas categorías se enseñan antes de agrupar el resto en "Otras". La
#: dona anterior intentaba mostrar todas y las rebanadas de 1–3% se encimaban.
MAX_CATEGORIES = 4

#: Horario visible en la gráfica de "hoy" aunque no haya ventas en esas horas.
DEFAULT_OPEN_HOUR = 8
DEFAULT_CLOSE_HOUR = 21

#: Después de cuántos días sin respaldo se avisa.
BACKUP_STALE_DAYS = 7


# ── DTOs ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PeriodWindow(Serializable):
    """El tramo que se mide y el tramo equivalente con el que se compara."""

    key: str
    label: str
    start: _dt.datetime
    end: _dt.datetime
    previous_start: _dt.datetime
    previous_end: _dt.datetime
    comparison_label: str


@dataclass(frozen=True)
class Metric(Serializable):
    """Un número con su valor del período anterior."""

    value: float
    previous: float
    #: None cuando el período anterior fue cero: no hay tendencia honesta.
    change_pct: float | None = None

    @property
    def is_up(self) -> bool:
        return (self.change_pct or 0) > 0


@dataclass(frozen=True)
class SeriesPoint(Serializable):
    label: str
    value: float
    #: La barra del momento actual (la hora, el día o el mes en curso).
    is_current: bool = False


@dataclass(frozen=True)
class CategoryShare(Serializable):
    name: str
    revenue: float
    share_pct: float


@dataclass(frozen=True)
class ProductRank(Serializable):
    name: str
    units: float
    revenue: float
    #: None si el usuario no puede ver utilidades.
    profit: float | None = None


@dataclass(frozen=True)
class PaymentShare(Serializable):
    method: str
    label: str
    total: float
    share_pct: float


@dataclass(frozen=True)
class RecentSale(Serializable):
    id: int
    date: _dt.datetime
    total: float
    method: str
    method_label: str
    items: int
    user_name: str


#: Qué tan urgente es una alerta.
ALERT_CRITICAL = "urgente"
ALERT_WARNING = "atencion"
ALERT_INFO = "info"


@dataclass(frozen=True)
class Alert(Serializable):
    """Algo que el dueño debería atender hoy."""

    key: str
    severity: str
    title: str
    detail: str
    #: A qué sección lleva el botón. Nombre tal como aparece en el sidebar.
    target: str = ""
    action_label: str = ""


@dataclass(frozen=True)
class DashboardData(Serializable):
    window: PeriodWindow
    revenue: Metric
    tickets: Metric
    avg_ticket: Metric
    items_sold: float
    #: None si el usuario no puede ver utilidades.
    profit: Metric | None
    margin_pct: float | None
    series: list[SeriesPoint] = field(default_factory=list)
    categories: list[CategoryShare] = field(default_factory=list)
    top_products: list[ProductRank] = field(default_factory=list)
    payments: list[PaymentShare] = field(default_factory=list)
    recent_sales: list[RecentSale] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    #: "14:00", la hora que más vende en el período. "" si no hay ventas.
    busiest_hour: str = ""
    register_open: bool = False

    @property
    def is_empty(self) -> bool:
        return self.tickets.value == 0


# ── Ventanas de tiempo ───────────────────────────────────────────────────


def window_for(period: str, now: _dt.datetime | None = None) -> PeriodWindow:
    """El tramo actual y su equivalente anterior. Ver el docstring del módulo."""
    now = now or _dt.datetime.now()
    today = now.date()

    if period == PERIOD_WEEK:
        start = _dt.datetime.combine(today - _dt.timedelta(days=today.weekday()), _dt.time.min)
        previous_start = start - _dt.timedelta(days=7)
    elif period == PERIOD_MONTH:
        start = _dt.datetime.combine(today.replace(day=1), _dt.time.min)
        previous_month_last = start.date() - _dt.timedelta(days=1)
        previous_start = _dt.datetime.combine(previous_month_last.replace(day=1), _dt.time.min)
    elif period == PERIOD_YEAR:
        start = _dt.datetime(today.year, 1, 1)
        previous_start = _dt.datetime(today.year - 1, 1, 1)
    else:
        period = PERIOD_TODAY
        start = _dt.datetime.combine(today, _dt.time.min)
        previous_start = start - _dt.timedelta(days=1)

    elapsed = now - start
    previous_end = previous_start + elapsed

    # El mes pasado puede ser más corto: el 31 de marzo no tiene equivalente
    # en febrero. Se recorta al último instante de ese mes.
    if period == PERIOD_MONTH:
        previous_month_end = start - _dt.timedelta(microseconds=1)
        previous_end = min(previous_end, previous_month_end)

    return PeriodWindow(
        key=period,
        label=PERIOD_LABELS[period],
        start=start,
        end=now,
        previous_start=previous_start,
        previous_end=previous_end,
        comparison_label=PREVIOUS_LABELS[period],
    )


# ── Carga ────────────────────────────────────────────────────────────────


def load(period: str = PERIOD_TODAY, now: _dt.datetime | None = None) -> DashboardData:
    """Todo lo que la pantalla necesita, en una sola llamada."""
    from zyra.services import auth_service

    window = window_for(period, now)
    can_see_profit = auth_service.can("ver_reportes")

    with session_scope() as db:
        current = period_totals(db, window.start, window.end)
        previous = period_totals(db, window.previous_start, window.previous_end)

        revenue = _metric(current["revenue"], previous["revenue"])
        tickets = _metric(current["tickets"], previous["tickets"])
        avg_ticket = _metric(
            current["revenue"] / current["tickets"] if current["tickets"] else 0.0,
            previous["revenue"] / previous["tickets"] if previous["tickets"] else 0.0,
        )

        profit = margin = None
        if can_see_profit:
            profit = _metric(current["profit"], previous["profit"])
            margin = (
                current["profit"] / current["revenue"] * 100
                if current["revenue"]
                else 0.0
            )

        data = DashboardData(
            window=window,
            revenue=revenue,
            tickets=tickets,
            avg_ticket=avg_ticket,
            items_sold=current["items"],
            profit=profit,
            margin_pct=margin,
            series=_series(db, window),
            categories=_categories(db, window),
            top_products=top_products(db, window.start, window.end, can_see_profit),
            payments=payment_breakdown(db, window.start, window.end),
            recent_sales=_recent_sales(db),
            busiest_hour=_busiest_hour(db, window),
        )

    alerts, register_open = _alerts()
    # `DashboardData` es inmutable; se reconstruye con las alertas.
    return DashboardData(**{**_as_kwargs(data), "alerts": alerts, "register_open": register_open})


def _as_kwargs(data: DashboardData) -> dict:
    from dataclasses import fields

    return {f.name: getattr(data, f.name) for f in fields(data)}


def _metric(current: float, previous: float) -> Metric:
    return Metric(
        value=float(current or 0.0),
        previous=float(previous or 0.0),
        change_pct=pct_change(float(current or 0.0), float(previous or 0.0)),
    )


def period_totals(db, start: _dt.datetime, end: _dt.datetime) -> dict[str, float]:
    """Ingresos, tickets, piezas y utilidad de un tramo. Dos consultas, no N.

    También lo usa Reportes para comparar contra el período anterior.
    """
    revenue, tickets = (
        db.query(func.coalesce(func.sum(Sale.total), 0.0), func.count(Sale.id))
        .filter(Sale.date >= start, Sale.date <= end)
        .one()
    )
    items, profit = (
        db.query(
            func.coalesce(func.sum(SaleItem.quantity), 0.0),
            func.coalesce(
                func.sum((SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity),
                0.0,
            ),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .filter(Sale.date >= start, Sale.date <= end)
        .one()
    )
    return {
        "revenue": float(revenue or 0.0),
        "tickets": float(tickets or 0),
        "items": float(items or 0.0),
        "profit": float(profit or 0.0),
    }


def _series(db, window: PeriodWindow) -> list[SeriesPoint]:
    """Ventas por hora (hoy), día (semana y mes) o mes (año)."""
    now = window.end

    if window.key == PERIOD_TODAY:
        rows = dict(
            db.query(cast(func.strftime("%H", Sale.date), Integer), func.sum(Sale.total))
            .filter(Sale.date >= window.start, Sale.date <= window.end)
            .group_by(func.strftime("%H", Sale.date))
            .all()
        )
        hours_with_sales = [h for h in rows if rows[h]]
        first = min([DEFAULT_OPEN_HOUR, *hours_with_sales])
        last = max([DEFAULT_CLOSE_HOUR, now.hour, *hours_with_sales])
        return [
            SeriesPoint(f"{hour}h", float(rows.get(hour, 0.0) or 0.0), hour == now.hour)
            for hour in range(first, last + 1)
        ]

    if window.key == PERIOD_YEAR:
        rows = dict(
            db.query(cast(func.strftime("%m", Sale.date), Integer), func.sum(Sale.total))
            .filter(Sale.date >= window.start, Sale.date <= window.end)
            .group_by(func.strftime("%m", Sale.date))
            .all()
        )
        return [
            SeriesPoint(
                MONTHS_SHORT_ES[month - 1].capitalize(),
                float(rows.get(month, 0.0) or 0.0),
                month == now.month,
            )
            for month in range(1, 13)
        ]

    # Semana y mes: por día.
    rows = dict(
        db.query(func.date(Sale.date), func.sum(Sale.total))
        .filter(Sale.date >= window.start, Sale.date <= window.end)
        .group_by(func.date(Sale.date))
        .all()
    )
    start_day = window.start.date()
    if window.key == PERIOD_WEEK:
        days = [start_day + _dt.timedelta(days=i) for i in range(7)]
        label = lambda d: DAYS_SHORT_ES[d.weekday()].capitalize()  # noqa: E731
    else:
        total_days = calendar.monthrange(start_day.year, start_day.month)[1]
        days = [start_day.replace(day=i) for i in range(1, total_days + 1)]
        label = lambda d: str(d.day)  # noqa: E731

    return [
        SeriesPoint(label(day), float(rows.get(day.isoformat(), 0.0) or 0.0), day == now.date())
        for day in days
    ]


def _categories(db, window: PeriodWindow) -> list[CategoryShare]:
    rows = (
        db.query(
            func.coalesce(Category.name, "SIN CATEGORÍA"),
            func.sum(SaleItem.subtotal),
        )
        .join(Sale, SaleItem.sale_id == Sale.id)
        .join(Product, SaleItem.product_id == Product.id)
        .outerjoin(Category, Product.category_id == Category.id)
        .filter(Sale.date >= window.start, Sale.date <= window.end)
        .group_by(Category.name)
        .order_by(func.sum(SaleItem.subtotal).desc())
        .all()
    )
    total = sum(float(value or 0) for _, value in rows)
    if not total:
        return []

    shares = [(name, float(value or 0)) for name, value in rows]
    if len(shares) > MAX_CATEGORIES:
        head = shares[: MAX_CATEGORIES - 1]
        rest = sum(value for _, value in shares[MAX_CATEGORIES - 1 :])
        shares = [*head, ("OTRAS", rest)]

    return [CategoryShare(name, value, value / total * 100) for name, value in shares]


def top_products(
    db, start: _dt.datetime, end: _dt.datetime, with_profit: bool, limit: int = 5
) -> list[ProductRank]:
    """Lo más vendido del tramo, por ingreso. También lo usa Reportes."""
    rows = (
        db.query(
            Product.name,
            func.sum(SaleItem.quantity),
            func.sum(SaleItem.subtotal),
            func.sum((SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity),
        )
        .join(SaleItem, Product.id == SaleItem.product_id)
        .join(Sale, SaleItem.sale_id == Sale.id)
        .filter(Sale.date >= start, Sale.date <= end)
        .group_by(Product.id)
        .order_by(func.sum(SaleItem.subtotal).desc())
        .limit(limit)
        .all()
    )
    return [
        ProductRank(
            name=name,
            units=float(units or 0),
            revenue=float(revenue or 0),
            profit=float(profit or 0) if with_profit else None,
        )
        for name, units, revenue, profit in rows
    ]


def payment_breakdown(db, start: _dt.datetime, end: _dt.datetime) -> list[PaymentShare]:
    """Cuánto entró por cada forma de pago. También lo usa Reportes."""
    rows = (
        db.query(Sale.payment_method, func.sum(Sale.total))
        .filter(Sale.date >= start, Sale.date <= end)
        .group_by(Sale.payment_method)
        .order_by(func.sum(Sale.total).desc())
        .all()
    )
    total = sum(float(value or 0) for _, value in rows)
    if not total:
        return []
    return [
        PaymentShare(
            method=method or PAYMENT_CASH,
            label=PAYMENT_LABELS.get(method or PAYMENT_CASH, (method or "").capitalize()),
            total=float(value or 0),
            share_pct=float(value or 0) / total * 100,
        )
        for method, value in rows
    ]


def _recent_sales(db, limit: int = 6) -> list[RecentSale]:
    """Las últimas ventas, sin importar el período: es lo que "acaba de pasar"."""
    items_per_sale = (
        db.query(SaleItem.sale_id, func.count(SaleItem.id).label("item_count"))
        .group_by(SaleItem.sale_id)
        .subquery()
    )
    rows = (
        # `item_count`, no `items`: `.c.items` choca con el método `.items()`
        # de la colección de columnas de SQLAlchemy.
        db.query(Sale, items_per_sale.c.item_count, User.name)
        .outerjoin(items_per_sale, items_per_sale.c.sale_id == Sale.id)
        .outerjoin(User, User.id == Sale.user_id)
        .order_by(Sale.date.desc())
        .limit(limit)
        .all()
    )
    return [
        RecentSale(
            id=sale.id,
            date=sale.date,
            total=float(sale.total or 0),
            method=sale.payment_method or PAYMENT_CASH,
            method_label=PAYMENT_LABELS.get(sale.payment_method, sale.payment_method or ""),
            items=int(items or 0),
            user_name=user_name or "—",
        )
        for sale, items, user_name in rows
    ]


def _busiest_hour(db, window: PeriodWindow) -> str:
    """La hora que más vende. Sirve para saber cuándo reforzar la caja."""
    row = (
        db.query(func.strftime("%H", Sale.date), func.sum(Sale.total))
        .filter(Sale.date >= window.start, Sale.date <= window.end)
        .group_by(func.strftime("%H", Sale.date))
        .order_by(func.sum(Sale.total).desc())
        .first()
    )
    if row is None or not row[1]:
        return ""
    return f"{int(row[0])}:00"


# ── Alertas ──────────────────────────────────────────────────────────────


def _alerts() -> tuple[list[Alert], bool]:
    """Lo que hay que atender, de lo más urgente a lo menos.

    Cada fuente se consulta por separado y un error en una no tumba las demás:
    si falla leer los respaldos, la alerta de "caja cerrada" tiene que salir
    igual.
    """
    from zyra.config.settings import get_settings
    from zyra.services import auth_service

    alerts: list[Alert] = []
    register_open = False

    try:
        from zyra.services import cash_service

        register_open = cash_service.is_open()
        if not register_open and get_settings().require_open_register:
            alerts.append(
                Alert(
                    "caja_cerrada",
                    ALERT_CRITICAL,
                    "La caja está cerrada",
                    "Ábrela con el fondo del día para poder cobrar.",
                    target="Caja",
                    action_label="Abrir caja",
                )
            )
    except Exception:
        logger.exception("Alerta de caja")

    try:
        # Conteo en SQL: el dashboard se refresca cada minuto y cargar el
        # catálogo completo (3 000 productos) sólo para contar costaba ~120 ms.
        with session_scope() as db:
            activos = db.query(Product).filter(Product.active.is_(True))
            out_count = activos.filter(Product.stock <= 0).count()
            low_count = activos.filter(
                Product.stock > 0, Product.stock <= Product.stock_min
            ).count()
            out_names = [
                name
                for (name,) in db.query(Product.name)
                .filter(Product.active.is_(True), Product.stock <= 0)
                .order_by(Product.name)
                .limit(3)
            ]
            low_names = [
                name
                for (name,) in db.query(Product.name)
                .filter(
                    Product.active.is_(True),
                    Product.stock > 0,
                    Product.stock <= Product.stock_min,
                )
                .order_by(Product.stock)
                .limit(3)
            ]

        if out_count:
            alerts.append(
                Alert(
                    "agotados",
                    ALERT_CRITICAL,
                    f"{out_count} producto{'s' if out_count != 1 else ''} "
                    f"agotado{'s' if out_count != 1 else ''}",
                    ", ".join(out_names) + ("…" if out_count > 3 else ""),
                    target="Inventario",
                    action_label="Ver inventario",
                )
            )
        if low_count:
            alerts.append(
                Alert(
                    "stock_bajo",
                    ALERT_WARNING,
                    f"{low_count} con stock bajo",
                    ", ".join(low_names) + ("…" if low_count > 3 else ""),
                    target="Inventario",
                    action_label="Resurtir",
                )
            )
    except Exception:
        logger.exception("Alerta de inventario")

    try:
        if auth_service.can("cobrar_fiado"):
            from zyra.core.formatting import fmt_money
            from zyra.services import loans_service

            summary = loans_service.summary()
            if summary.overdue_count:
                alerts.append(
                    Alert(
                        "creditos_vencidos",
                        ALERT_CRITICAL,
                        f"{fmt_money(summary.overdue_amount)} en créditos vencidos",
                        f"{summary.overdue_count} cliente{'s' if summary.overdue_count != 1 else ''} "
                        "con pagos atrasados.",
                        target="Créditos",
                        action_label="Ver créditos",
                    )
                )
            if summary.due_soon_count:
                alerts.append(
                    Alert(
                        "creditos_por_vencer",
                        ALERT_INFO,
                        f"{summary.due_soon_count} pago{'s' if summary.due_soon_count != 1 else ''} "
                        "vence esta semana",
                        "Recuérdales antes de que se atrasen.",
                        target="Créditos",
                        action_label="Ver créditos",
                    )
                )
    except Exception:
        logger.exception("Alerta de créditos")

    try:
        if auth_service.can("ver_cortes"):
            from zyra.core.formatting import fmt_money
            from zyra.services import cash_service

            descuadres = cash_service.sessions_with_difference(days=7)
            if descuadres:
                faltante = sum(c.difference for c in descuadres if c.difference < 0)
                alerts.append(
                    Alert(
                        "cortes_descuadrados",
                        ALERT_WARNING,
                        f"{len(descuadres)} corte{'s' if len(descuadres) != 1 else ''} "
                        "no cuadró esta semana",
                        f"Faltante acumulado: {fmt_money(abs(faltante))}."
                        if faltante
                        else "Hubo sobrantes; revisa los movimientos.",
                        target="Caja",
                        action_label="Ver cortes",
                    )
                )
    except Exception:
        logger.exception("Alerta de cortes")

    try:
        if auth_service.can("respaldar"):
            from zyra.data.storage import LocalStorage

            # `LocalStorage.list()` sólo lee la fecha de cada archivo.
            # `backup_service.list_backups()` abriría cada ZIP para leer su
            # manifiesto, y esto corre cada minuto.
            ultimo = max((b.modified for b in LocalStorage().list()), default=None)
            if ultimo is None or (_dt.datetime.now() - ultimo).days >= BACKUP_STALE_DAYS:
                detalle = (
                    "Nunca se ha hecho un respaldo."
                    if ultimo is None
                    else f"El último fue hace {(_dt.datetime.now() - ultimo).days} días."
                )
                alerts.append(
                    Alert(
                        "respaldo",
                        ALERT_WARNING,
                        "Haz un respaldo",
                        detalle + " Si se descompone la computadora, se pierde todo.",
                        target="Configuración",
                        action_label="Respaldar",
                    )
                )
    except Exception:
        logger.exception("Alerta de respaldos")

    order = {ALERT_CRITICAL: 0, ALERT_WARNING: 1, ALERT_INFO: 2}
    alerts.sort(key=lambda a: order.get(a.severity, 9))
    return alerts, register_open
