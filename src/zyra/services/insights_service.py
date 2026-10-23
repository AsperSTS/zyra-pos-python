"""Insights del negocio.

La diferencia con Reportes: un reporte muestra números y el dueño saca la
conclusión; un insight **es** la conclusión, escrita en español y con la acción
sugerida. "Ganaste $4 300" es un reporte. "El martes vendes la mitad que el
sábado; considera cerrar más temprano" es un insight.

Cada insight lleva severidad y una acción concreta. Se ordenan por impacto en
dinero, no por orden alfabético: lo primero que ve el dueño debe ser lo que más
le cuesta.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.orm import Session

from zyra.core.formatting import fmt_money, pct_change
from zyra.core.money import line_pesos, sum_pesos
from zyra.core.periods import PeriodWindow, local_now, rolling_window
from zyra.core.serialization import Serializable
from zyra.data.models import Loan, Product, Sale
from zyra.services.financial_summary import (
    comparable_with_previous,
    net_margin,
    period_totals,
    product_movements,
    read_scope,
    revenue_movements,
)

SEVERITY_GOOD = "bueno"
SEVERITY_INFO = "info"
SEVERITY_WARNING = "atencion"
SEVERITY_CRITICAL = "urgente"

DAYS_ES = [
    "lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo",
]


def plural(count: int, singular: str, plural_form: str | None = None) -> str:
    """"1 cliente" / "3 clientes".

    Un insight que dice "1 clientes deben" se lee como error de la app y le
    quita credibilidad a todo lo demás de la pantalla.
    """
    if count == 1:
        return f"1 {singular}"
    return f"{count} {plural_form or singular + 's'}"


@dataclass(frozen=True)
class Insight(Serializable):
    """Una observación accionable."""

    title: str
    detail: str
    action: str
    severity: str = SEVERITY_INFO
    #: Nombre de ícono de `zyra.ui.icons` ("hielo", "fiado"…), no un emoji: el
    #: emoji lo dibuja la fuente del sistema y en Windows sale distinto o vacío.
    #: Un nombre también sirve igual a un cliente Flutter o web.
    icon: str = "insights"
    #: Pesos que están en juego. Ordena la lista; 0 si no aplica.
    impact: float = 0.0


def all_insights(days: int = 30, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Todos los insights, del más costoso al menos."""
    from zyra.services import auth_service

    auth_service.require("ver_insights")
    window = rolling_window(days, now)
    since, now = window.start, window.end
    generators = (
        _dead_stock,
        _negative_margin,
        _loans_overdue,
        _best_day_worst_day,
        _expenses_vs_profit,
        _out_of_stock_bestsellers,
        _rising_costs,
        _top_earner,
    )

    results: list[Insight] = []
    with read_scope(db) as snapshot:
        for generator in generators:
            try:
                results.extend(generator(since, now=now, db=snapshot))
            except Exception:  # un insight roto no debe tumbar la pantalla
                from loguru import logger

                logger.exception(f"Insight {generator.__name__} falló")

    order = {
        SEVERITY_CRITICAL: 0,
        SEVERITY_WARNING: 1,
        SEVERITY_INFO: 2,
        SEVERITY_GOOD: 3,
    }
    results.sort(key=lambda i: (order.get(i.severity, 9), -i.impact))
    return results


# ── Generadores ──────────────────────────────────────────────────────────


def _dead_stock(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Dinero parado en mercancía que no se mueve."""
    with read_scope(db) as db:
        movements = product_movements(since, local_now(now))
        sold_ids = {row[0] for row in db.query(movements.c.product_id)
                    .group_by(movements.c.product_id).having(func.sum(movements.c.quantity) > 0).all()}
        stale = (
            db.query(Product)
            .filter(Product.active.is_(True), Product.stock > 0)
            .all()
        )
        frozen = [
            (p.name, line_pesos(p.cost_price or 0, p.stock))
            for p in stale
            if p.id not in sold_ids and (p.cost_price or 0) > 0
        ]

    if not frozen:
        return []

    frozen.sort(key=lambda item: -item[1])
    total = sum(value for _name, value in frozen)
    if total < 100:
        return []

    worst = ", ".join(name for name, _v in frozen[:3])
    return [
        Insight(
            title=f"{fmt_money(total)} inmovilizados en mercancía sin ventas",
            detail=(
                f"{plural(len(frozen), 'producto no ha', 'productos no han')} tenido una sola venta en el "
                f"período. Los que más dinero inmovilizan: {worst}."
            ),
            action="Ponlos en oferta o déjalos de resurtir para liberar ese dinero.",
            severity=SEVERITY_WARNING if total > 1000 else SEVERITY_INFO,
            icon="hielo",
            impact=total,
        )
    ]


def _negative_margin(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Productos que se venden por debajo del costo."""
    with read_scope(db) as db:
        rows = (
            db.query(Product)
            .filter(
                Product.active.is_(True),
                Product.cost_price > 0,
                Product.sale_price <= Product.cost_price,
            )
            .all()
        )
        losers = [(p.name, p.cost_price - p.sale_price) for p in rows]

    if not losers:
        return []

    losers.sort(key=lambda item: -item[1])
    names = ", ".join(name for name, _ in losers[:3])
    return [
        Insight(
            title=f"{plural(len(losers), 'producto se vende', 'productos se venden')} con pérdida",
            detail=(
                f"El precio de venta es menor o igual al costo en: {names}. "
                "Cada pieza vendida genera pérdida."
            ),
            action="Aumente el precio o verifique que el costo capturado sea correcto.",
            severity=SEVERITY_CRITICAL,
            icon="baja",
            impact=sum(diff for _n, diff in losers) * 10,
        )
    ]


def _loans_overdue(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Fiados viejos: el dinero más fácil de perder."""
    cutoff = local_now(now) - _dt.timedelta(days=30)
    with read_scope(db) as db:
        rows = (
            db.query(Loan)
            .filter(Loan.is_paid.is_(False), Loan.date_issued < cutoff)
            .all()
        )
        old = [(loan.customer_name, loan.pending) for loan in rows]

    if not old:
        return []

    total = sum_pesos(*(amount for _name, amount in old))
    if total <= 0:
        return []

    old.sort(key=lambda item: -item[1])
    worst = ", ".join(f"{name} ({fmt_money(amount)})" for name, amount in old[:3])
    return [
        Insight(
            title=f"{fmt_money(total)} en fiados con más de un mes",
            detail=f"{plural(len(old), 'cliente debe', 'clientes deben')} desde hace más de 30 días: {worst}.",
            action="Contacte a los clientes con saldo pendiente: la probabilidad de cobro disminuye con el tiempo.",
            severity=SEVERITY_CRITICAL if total > 500 else SEVERITY_WARNING,
            icon="fiado",
            impact=total,
        )
    ]


def _best_day_worst_day(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Qué día de la semana vende y cuál no."""
    end = _dt.datetime.combine(local_now(now).date(), _dt.time.min)
    if (end.date() - since.date()).days < 14:
        return []
    with read_scope(db) as db:
        tickets = db.query(func.count(Sale.id)).filter(Sale.date >= since, Sale.date < end).scalar()
        if tickets < 14:
            return []
        movements = revenue_movements(since, end)
        day = func.date(movements.c.date)
        daily = dict(db.query(day, func.sum(movements.c.revenue)).group_by(day).all())
    by_weekday: dict[int, list[float]] = {i: [] for i in range(7)}
    day = since.date()
    while day < end.date():
        by_weekday[day.weekday()].append(float(daily.get(day.isoformat(), 0)))
        day += _dt.timedelta(days=1)

    averages = {
        day: sum(values) / len(values)
        for day, values in by_weekday.items()
        if values
    }
    if len(averages) < 4:
        return []

    best = max(averages, key=averages.get)
    worst = min(averages, key=averages.get)
    if averages[worst] <= 0:
        return []

    ratio = averages[best] / averages[worst]
    if ratio < 1.6:
        return []

    return [
        Insight(
            title=f"Las ventas de los {DAYS_ES[best]} son {ratio:.1f}× las de los {DAYS_ES[worst]}",
            detail=(
                f"Promedio diario neto: {fmt_money(averages[best])} en {DAYS_ES[best]} "
                f"contra {fmt_money(averages[worst])} en {DAYS_ES[worst]}."
            ),
            action=(
                f"Reforzar personal y surtido los {DAYS_ES[best]}; "
                f"los {DAYS_ES[worst]} admiten un horario o una plantilla reducidos."
            ),
            severity=SEVERITY_INFO,
            icon="calendario",
            impact=(averages[best] - averages[worst]) * 4,
        )
    ]


def _expenses_vs_profit(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """¿La utilidad alcanza para pagar los gastos?"""
    with read_scope(db) as db:
        totals = period_totals(db, since, local_now(now))
    profit, expenses = totals["profit"], totals["expenses"]

    if expenses <= 0:
        return []

    net = profit - expenses
    if net < 0:
        return [
            Insight(
                title=f"El negocio pierde {fmt_money(abs(net))} en el período",
                detail=(
                    f"Utilidad de ventas: {fmt_money(profit)}. "
                    f"Gastos: {fmt_money(expenses)}."
                ),
                action="Revise los gastos más grandes o aumente el margen de los productos más vendidos.",
                severity=SEVERITY_CRITICAL,
                icon="alerta",
                impact=abs(net),
            )
        ]

    coverage = profit / expenses
    if coverage < 1.3:
        return [
            Insight(
                title=f"Los gastos se comen el {expenses / profit * 100:.0f}% de su utilidad",
                detail=(
                    f"Quedan {fmt_money(net)} libres después de gastos. "
                    "El margen es reducido: un mes de ventas bajas dejaría pérdidas."
                ),
                action="Identifique el gasto más grande que pueda reducirse.",
                severity=SEVERITY_WARNING,
                icon="billetera",
                impact=expenses,
            )
        ]

    return [
        Insight(
            title=f"Quedan {fmt_money(net)} libres después de gastos",
            detail=(
                f"Utilidad {fmt_money(profit)} contra {fmt_money(expenses)} de gastos: "
                f"la utilidad cubre los gastos {coverage:.1f} veces."
            ),
            action="Margen saludable. Considere reinvertir en el inventario de mayor rotación.",
            severity=SEVERITY_GOOD,
            icon="ok",
            impact=net,
        )
    ]


def _out_of_stock_bestsellers(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Lo que más se vende y ya no hay: venta que se está perdiendo hoy."""
    with read_scope(db) as db:
        movements = product_movements(since, local_now(now))
        rows = (db.query(Product.name, Product.stock,
                         func.sum(movements.c.quantity).label("sold"),
                         func.sum(movements.c.revenue).label("revenue"))
                .join(movements, Product.id == movements.c.product_id)
                .filter(Product.active.is_(True), Product.stock <= 0)
                .group_by(Product.id).having(func.sum(movements.c.quantity) > 0,
                                             func.sum(movements.c.revenue) > 0)
                .order_by(func.sum(movements.c.quantity).desc(), Product.id).limit(5).all())

    if not rows:
        return []

    lost = sum(row.revenue or 0 for row in rows)
    names = ", ".join(row.name for row in rows[:3])
    return [
        Insight(
            title=(f"{plural(len(rows), 'producto de mayor venta está agotado', 'productos de mayor venta están agotados')}"),
            detail=(
                f"{names}. En el período generaron {fmt_money(lost)}, "
                "y mientras estén agotados no pueden venderse."
            ),
            action="Resurtir estos productos es lo que más rápido recupera ventas.",
            severity=SEVERITY_CRITICAL,
            icon="inventario",
            impact=lost,
        )
    ]


def _rising_costs(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Costos que subieron sin que el precio de venta los siguiera."""
    from zyra.data.models import PriceChange

    with read_scope(db) as db:
        changes = (
            db.query(PriceChange)
            .filter(PriceChange.date >= since, PriceChange.date < local_now(now), PriceChange.new_cost_price > 0)
            .all()
        )
        squeezed = []
        for change in changes:
            old_margin = (change.old_sale_price or 0) - (change.old_cost_price or 0)
            new_margin = (change.new_sale_price or 0) - (change.new_cost_price or 0)
            if new_margin < old_margin - 0.01:
                name = change.product.name if change.product else "—"
                squeezed.append((name, old_margin - new_margin))

    if not squeezed:
        return []

    squeezed.sort(key=lambda item: -item[1])
    names = ", ".join(name for name, _ in squeezed[:3])
    return [
        Insight(
            title=f"El margen bajó en {plural(len(squeezed), 'producto')}",
            detail=(
                f"El costo subió más que el precio de venta en: {names}. "
                "Cada pieza deja menos utilidad que antes."
            ),
            action="Ajuste el precio de venta o busque otro proveedor.",
            severity=SEVERITY_WARNING,
            icon="baja",
            impact=sum(diff for _n, diff in squeezed) * 10,
        )
    ]


def _top_earner(since: _dt.datetime, *, now: _dt.datetime | None = None,
                 db: Session | None = None) -> list[Insight]:
    """Qué producto deja más utilidad — no el que más vende."""
    with read_scope(db) as db:
        movements = product_movements(since, local_now(now))
        profit = func.sum(movements.c.revenue - movements.c.cost)
        row = (db.query(Product.name, profit.label("profit"),
                        func.sum(movements.c.quantity).label("units"))
               .join(movements, Product.id == movements.c.product_id)
               .group_by(Product.id).having(profit > 0)
               .order_by(profit.desc(), Product.id).first())

    if row is None or not row.profit or row.profit <= 0:
        return []

    return [
        Insight(
            title=f"{row.name} es el producto que más utilidad genera",
            detail=(
                f"{fmt_money(row.profit)} de ganancia con {row.units:g} piezas "
                "en el período."
            ),
            action="Manténgalo surtido y visible: es el producto más rentable.",
            severity=SEVERITY_GOOD,
            icon="estrella",
            impact=row.profit,
        )
    ]


# ── Métricas de cabecera ─────────────────────────────────────────────────


@dataclass(frozen=True)
class HeadlineMetrics(Serializable):
    revenue: float
    profit: float
    expenses: float
    net: float
    tickets: int
    avg_ticket: float
    margin_pct: float | None
    gross_revenue: float = 0.0
    refunds: float = 0.0


def headline_metrics(days: int = 30, *, now: _dt.datetime | None = None) -> HeadlineMetrics:
    from zyra.services import auth_service

    auth_service.require("ver_insights")
    window = rolling_window(days, now)
    with read_scope() as db:
        return _headline(db, window)


def _headline(db: Session, window: PeriodWindow) -> HeadlineMetrics:
    totals = period_totals(db, window.start, window.end)
    revenue, profit, expenses, tickets = (totals[key] for key in ("revenue", "profit", "expenses", "tickets"))

    return HeadlineMetrics(
        revenue=revenue,
        profit=profit,
        expenses=expenses,
        net=profit - expenses,
        tickets=int(tickets),
        avg_ticket=revenue / tickets if tickets else 0.0,
        margin_pct=net_margin(profit, totals["known_revenue"]),
        gross_revenue=totals["gross_revenue"],
        refunds=totals["refunds"],
    )


from zyra.services.dashboard_service import CategoryShare  # noqa: E402


@dataclass(frozen=True)
class BusinessOverview(Serializable):
    days: int
    metrics: HeadlineMetrics
    revenue_change_pct: float | None
    categories: list[CategoryShare]
    findings: list[Insight]
    window: PeriodWindow | None = None


def overview(days: int = 30, *, now: _dt.datetime | None = None) -> BusinessOverview:
    """Resumen con recomendaciones verificables y comparación de igual duración."""
    from zyra.services import auth_service
    from zyra.services.dashboard_service import category_shares

    auth_service.require("ver_insights")
    window = rolling_window(days, now)
    with read_scope() as db:
        metrics = _headline(db, window)
        previous = period_totals(db, window.previous_start, window.previous_end)
        comparable = comparable_with_previous(db, window)
        categories = category_shares(db, window.start, window.end)
        findings = all_insights(days, now=window.end, db=db)
    return BusinessOverview(days, metrics, pct_change(metrics.revenue, previous["revenue"]) if comparable else None,
                            categories, findings, window)
