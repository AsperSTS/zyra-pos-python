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

from zyra.core.formatting import fmt_money
from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Expense, Loan, Product, Sale, SaleItem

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


def all_insights(days: int = 30) -> list[Insight]:
    """Todos los insights, del más costoso al menos."""
    since = _dt.datetime.now() - _dt.timedelta(days=days)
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
    for generator in generators:
        try:
            results.extend(generator(since))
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


def _dead_stock(since: _dt.datetime) -> list[Insight]:
    """Dinero parado en mercancía que no se mueve."""
    with session_scope() as db:
        sold_ids = {
            row[0]
            for row in db.query(SaleItem.product_id)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .distinct()
            .all()
        }
        stale = (
            db.query(Product)
            .filter(Product.active.is_(True), Product.stock > 0)
            .all()
        )
        frozen = [
            (p.name, p.stock * (p.cost_price or 0))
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
            title=f"Tienes {fmt_money(total)} parados en mercancía que no se vende",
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


def _negative_margin(since: _dt.datetime) -> list[Insight]:
    """Productos que se venden por debajo del costo."""
    with session_scope() as db:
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
                "Cada pieza que vendes te cuesta dinero."
            ),
            action="Sube el precio o revisa si el costo capturado está mal.",
            severity=SEVERITY_CRITICAL,
            icon="baja",
            impact=sum(diff for _n, diff in losers) * 10,
        )
    ]


def _loans_overdue(since: _dt.datetime) -> list[Insight]:
    """Fiados viejos: el dinero más fácil de perder."""
    cutoff = _dt.datetime.now() - _dt.timedelta(days=30)
    with session_scope() as db:
        rows = (
            db.query(Loan)
            .filter(Loan.is_paid.is_(False), Loan.date_issued < cutoff)
            .all()
        )
        old = [(loan.customer_name, loan.amount - loan.amount_paid) for loan in rows]

    if not old:
        return []

    total = sum(amount for _name, amount in old)
    if total <= 0:
        return []

    old.sort(key=lambda item: -item[1])
    worst = ", ".join(f"{name} ({fmt_money(amount)})" for name, amount in old[:3])
    return [
        Insight(
            title=f"{fmt_money(total)} en fiados con más de un mes",
            detail=f"{plural(len(old), 'cliente debe', 'clientes deben')} desde hace más de 30 días: {worst}.",
            action="Márcales o pásales un recordatorio; entre más tiempo pasa, menos se cobra.",
            severity=SEVERITY_CRITICAL if total > 500 else SEVERITY_WARNING,
            icon="fiado",
            impact=total,
        )
    ]


def _best_day_worst_day(since: _dt.datetime) -> list[Insight]:
    """Qué día de la semana vende y cuál no."""
    with session_scope() as db:
        sales = (
            db.query(Sale.date, Sale.total).filter(Sale.date >= since).all()
        )

    if len(sales) < 14:
        return []

    by_weekday: dict[int, list[float]] = {i: [] for i in range(7)}
    for date, total in sales:
        by_weekday[date.weekday()].append(total or 0.0)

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
            title=f"Los {DAYS_ES[best]} vendes {ratio:.1f}× más que los {DAYS_ES[worst]}",
            detail=(
                f"Promedio por venta: {fmt_money(averages[best])} en {DAYS_ES[best]} "
                f"contra {fmt_money(averages[worst])} en {DAYS_ES[worst]}."
            ),
            action=(
                f"Ten más gente y más surtido los {DAYS_ES[best]}; "
                f"los {DAYS_ES[worst]} puedes ahorrar en horario o personal."
            ),
            severity=SEVERITY_INFO,
            icon="calendario",
            impact=(averages[best] - averages[worst]) * 4,
        )
    ]


def _expenses_vs_profit(since: _dt.datetime) -> list[Insight]:
    """¿La utilidad alcanza para pagar los gastos?"""
    with session_scope() as db:
        profit = (
            db.query(
                func.sum((SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity)
            )
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .scalar()
            or 0.0
        )
        expenses = (
            db.query(func.sum(Expense.amount))
            .filter(Expense.date >= since)
            .scalar()
            or 0.0
        )

    if expenses <= 0:
        return []

    net = profit - expenses
    if net < 0:
        return [
            Insight(
                title=f"Estás perdiendo {fmt_money(abs(net))} en el período",
                detail=(
                    f"Utilidad de ventas: {fmt_money(profit)}. "
                    f"Gastos: {fmt_money(expenses)}."
                ),
                action="Revisa los gastos más grandes o sube el margen de lo que más vendes.",
                severity=SEVERITY_CRITICAL,
                icon="alerta",
                impact=abs(net),
            )
        ]

    coverage = profit / expenses
    if coverage < 1.3:
        return [
            Insight(
                title=f"Los gastos se comen el {expenses / profit * 100:.0f}% de tu utilidad",
                detail=(
                    f"Te quedan {fmt_money(net)} libres después de gastos. "
                    "El margen es delgado: un mes flojo te deja en números rojos."
                ),
                action="Identifica el gasto más grande que puedas recortar.",
                severity=SEVERITY_WARNING,
                icon="billetera",
                impact=expenses,
            )
        ]

    return [
        Insight(
            title=f"Te quedan {fmt_money(net)} libres después de gastos",
            detail=(
                f"Utilidad {fmt_money(profit)} contra {fmt_money(expenses)} de gastos: "
                f"cubres tus costos {coverage:.1f} veces."
            ),
            action="Buen margen. Considera reinvertir en el inventario que más rota.",
            severity=SEVERITY_GOOD,
            icon="ok",
            impact=net,
        )
    ]


def _out_of_stock_bestsellers(since: _dt.datetime) -> list[Insight]:
    """Lo que más se vende y ya no hay: venta que se está perdiendo hoy."""
    with session_scope() as db:
        rows = (
            db.query(
                Product.name,
                Product.stock,
                func.sum(SaleItem.quantity).label("sold"),
                func.sum(SaleItem.subtotal).label("revenue"),
            )
            .join(SaleItem, Product.id == SaleItem.product_id)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since, Product.active.is_(True))
            .group_by(Product.id)
            .having(Product.stock <= 0)
            .order_by(func.sum(SaleItem.quantity).desc())
            .limit(5)
            .all()
        )

    if not rows:
        return []

    lost = sum(row.revenue or 0 for row in rows)
    names = ", ".join(row.name for row in rows[:3])
    return [
        Insight(
            title=(f"{plural(len(rows), 'producto que más vendes está agotado', 'productos que más vendes están agotados')}"),
            detail=(
                f"{names}. En el período generaron {fmt_money(lost)}, "
                "y ahorita no le puedes vender ninguno a nadie."
            ),
            action="Resurtir esto es lo que más rápido te devuelve dinero.",
            severity=SEVERITY_CRITICAL,
            icon="inventario",
            impact=lost,
        )
    ]


def _rising_costs(since: _dt.datetime) -> list[Insight]:
    """Costos que subieron sin que el precio de venta los siguiera."""
    from zyra.data.models import PriceChange

    with session_scope() as db:
        changes = (
            db.query(PriceChange)
            .filter(PriceChange.date >= since, PriceChange.new_cost_price > 0)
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
                "Ganas menos por cada pieza que antes."
            ),
            action="Ajusta el precio de venta o busca otro proveedor.",
            severity=SEVERITY_WARNING,
            icon="baja",
            impact=sum(diff for _n, diff in squeezed) * 10,
        )
    ]


def _top_earner(since: _dt.datetime) -> list[Insight]:
    """Qué producto deja más utilidad — no el que más vende."""
    with session_scope() as db:
        row = (
            db.query(
                Product.name,
                func.sum(
                    (SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity
                ).label("profit"),
                func.sum(SaleItem.quantity).label("units"),
            )
            .join(SaleItem, Product.id == SaleItem.product_id)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .group_by(Product.id)
            .order_by(
                func.sum(
                    (SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity
                ).desc()
            )
            .first()
        )

    if row is None or not row.profit or row.profit <= 0:
        return []

    return [
        Insight(
            title=f"{row.name} es lo que más utilidad te deja",
            detail=(
                f"{fmt_money(row.profit)} de ganancia con {row.units:g} piezas "
                "en el período."
            ),
            action="Tenlo siempre surtido y a la vista; es tu mejor producto.",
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
    margin_pct: float


def headline_metrics(days: int = 30) -> HeadlineMetrics:
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as db:
        revenue = (
            db.query(func.sum(Sale.total)).filter(Sale.date >= since).scalar() or 0.0
        )
        tickets = (
            db.query(func.count(Sale.id)).filter(Sale.date >= since).scalar() or 0
        )
        profit = (
            db.query(
                func.sum((SaleItem.unit_price - SaleItem.unit_cost) * SaleItem.quantity)
            )
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(Sale.date >= since)
            .scalar()
            or 0.0
        )
        expenses = (
            db.query(func.sum(Expense.amount)).filter(Expense.date >= since).scalar()
            or 0.0
        )

    return HeadlineMetrics(
        revenue=revenue,
        profit=profit,
        expenses=expenses,
        net=profit - expenses,
        tickets=tickets,
        avg_ticket=revenue / tickets if tickets else 0.0,
        margin_pct=(profit / revenue * 100) if revenue else 0.0,
    )
