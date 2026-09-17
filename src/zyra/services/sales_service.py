"""Carrito y registro de ventas."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

from loguru import logger

from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Customer, Loan, Product, Sale, SaleItem
from zyra.data.models.sales import PAYMENT_CREDIT


class SaleError(Exception):
    """Error al cobrar (carrito vacío, sin stock, cliente faltante...)."""


@dataclass
class CartLine(Serializable):
    product_id: int
    barcode: str
    name: str
    price: float
    cost: float
    quantity: float = 1.0
    stock: float = 0.0

    @property
    def subtotal(self) -> float:
        return self.price * self.quantity


@dataclass
class Cart(Serializable):
    """Carrito en memoria de una pestaña del POS.

    Antes era una lista de dicts manipulada directamente por el widget; mover
    las reglas aquí permite probar "agregar el mismo producto dos veces suma
    cantidades" sin abrir una ventana.
    """

    lines: list[CartLine] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(line.subtotal for line in self.lines)

    @property
    def item_count(self) -> float:
        return sum(line.quantity for line in self.lines)

    def add(self, product, quantity: float = 1.0) -> CartLine:
        for line in self.lines:
            if line.product_id == product.id:
                line.quantity += quantity
                return line
        line = CartLine(
            product_id=product.id,
            barcode=product.barcode,
            name=product.name,
            price=product.sale_price,
            cost=product.cost_price,
            quantity=quantity,
            stock=product.stock,
        )
        self.lines.append(line)
        return line

    def set_quantity(self, index: int, quantity: float) -> None:
        if quantity <= 0:
            self.remove(index)
            return
        self.lines[index].quantity = quantity

    def remove(self, index: int) -> None:
        if 0 <= index < len(self.lines):
            del self.lines[index]

    def clear(self) -> None:
        self.lines.clear()

    def is_empty(self) -> bool:
        return not self.lines


@dataclass(frozen=True)
class SaleResult(Serializable):
    sale_id: int
    total: float
    paid: float
    change: float
    method: str


def checkout(
    cart: Cart,
    method: str,
    paid: float,
    customer_name: str = "",
    notes: str = "",
    register: int = 1,
) -> SaleResult:
    """Registra la venta, descuenta stock y, si es fiado, abre el préstamo.

    Todo en una sola transacción: el monolito podía dejar el stock descontado
    con la venta a medias si algo fallaba entre medias.
    """
    from zyra.services import auth_service

    auth_service.require("vender")

    # Sin turno abierto, esta venta no cabría en ningún corte.
    from zyra.config.settings import get_settings

    if get_settings().require_open_register:
        from zyra.services import cash_service

        cash_service.require_open()

    if cart.is_empty():
        raise SaleError("Agrega artículos antes de cobrar.")

    method = method.lower()
    total = cart.total

    if method == PAYMENT_CREDIT:
        auth_service.require("crear_fiado")
        if not customer_name.strip():
            raise SaleError("Un fiado necesita el nombre del cliente.")

    change = max(0.0, paid - total) if method == "efectivo" else 0.0
    if method == "efectivo" and paid < total:
        raise SaleError("El monto recibido es menor al total.")

    with session_scope() as session:
        sale = Sale(
            total=total,
            payment=paid,
            change=change,
            payment_method=method,
            notes=notes,
            register=register,
            user_id=auth_service.current_user_id(),
        )
        session.add(sale)
        session.flush()

        for line in cart.lines:
            session.add(
                SaleItem(
                    sale_id=sale.id,
                    product_id=line.product_id,
                    quantity=line.quantity,
                    unit_price=line.price,
                    unit_cost=line.cost,
                    subtotal=line.subtotal,
                )
            )
            product = session.get(Product, line.product_id)
            if product is not None:
                product.stock = max(0.0, (product.stock or 0.0) - line.quantity)

        if method == PAYMENT_CREDIT:
            customer = _get_or_create_customer(session, customer_name.strip())
            sale.customer_id = customer.id
            session.add(
                Loan(
                    customer_id=customer.id,
                    customer_name=customer.name,
                    phone=customer.phone or "",
                    amount=total,
                    sale_id=sale.id,
                    notes=notes or f"Venta #{sale.id}",
                )
            )

        sale_id = sale.id

    # Un precio pudo quedar programado para "cuando se acabe el stock viejo";
    # esta venta pudo ser justo la que lo agotó.
    from zyra.services.stock_service import apply_pending_price_changes

    apply_pending_price_changes()

    from zyra.data.models.audit import AUDIT_SALE
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_SALE,
        f"{len(cart.lines)} artículo(s) por {total:.2f} ({method})",
        target_type="venta",
        target_id=sale_id,
    )
    logger.info(f"Venta #{sale_id} — {total:.2f} ({method})")
    return SaleResult(sale_id, total, paid, change, method)


def _get_or_create_customer(session, name: str) -> Customer:
    customer = session.query(Customer).filter(Customer.name == name).first()
    if customer is None:
        customer = Customer(name=name)
        session.add(customer)
        session.flush()
    return customer


def today_summary() -> dict[str, float]:
    """KPIs del día: ventas, tickets, utilidad y tendencia.

    La tendencia compara contra **ayer a la misma hora**, no contra ayer
    completo. La versión anterior comparaba el día a medias contra el día
    entero y marcaba "↓ 100%" todas las mañanas. Delega en
    `dashboard_service`, que es donde vive la regla.

    `trend` es 0.0 cuando ayer a esta hora no hubo ventas: sin base no hay
    tendencia honesta.
    """
    from zyra.services import dashboard_service

    datos = dashboard_service.load(dashboard_service.PERIOD_TODAY)
    profit = datos.profit.value if datos.profit is not None else 0.0
    return {
        "sales": datos.revenue.value,
        "tickets": datos.tickets.value,
        "profit": profit,
        "trend": datos.revenue.change_pct or 0.0,
    }


#: Billetes y monedas grandes en circulación en México.
BILLS_MXN = (20, 50, 100, 200, 500, 1000)


def suggest_cash_amounts(total: float, limit: int = 4) -> list[float]:
    """Montos con los que probablemente pague el cliente.

    Para no teclear: con un total de $187 se sugiere `[187, 200, 500, 1000]`.
    El primero siempre es el exacto; los demás son el billete más chico que
    alcanza y los siguientes hacia arriba, más el redondeo a la siguiente
    decena si queda entre medias (con $187, $190 es un pago común).

    Sin duplicados, en orden, y nunca un monto menor al total.
    """
    if total <= 0:
        return []

    total = round(total, 2)
    candidates: list[float] = [total]

    next_ten = float(int(-(-total // 10)) * 10)
    if next_ten > total and next_ten not in BILLS_MXN:
        candidates.append(next_ten)

    candidates.extend(float(bill) for bill in BILLS_MXN if bill > total)

    # Para totales grandes, múltiplos de 500 hacia arriba.
    if total >= max(BILLS_MXN):
        step = 500.0
        candidates.append(float(int(-(-total // step)) * step))
        candidates.append(float(int(-(-total // step)) * step + step))

    seen: set[float] = set()
    result: list[float] = []
    for amount in sorted(candidates):
        if amount >= total and amount not in seen:
            seen.add(amount)
            result.append(amount)
    return result[:limit]


@dataclass(frozen=True)
class DaySaleLine(Serializable):
    name: str
    quantity: float
    unit_price: float
    subtotal: float


@dataclass(frozen=True)
class DaySale(Serializable):
    """Una venta del día, con sus renglones, para la consulta rápida (F3)."""

    id: int
    date: _dt.datetime
    total: float
    method: str
    user_name: str
    lines: list[DaySaleLine] = field(default_factory=list)

    @property
    def item_count(self) -> float:
        return sum(line.quantity for line in self.lines)


def sales_for_day(day: _dt.date | None = None) -> list[DaySale]:
    """Las ventas de un día, de la más reciente a la más vieja.

    Carga los renglones y el cajero en tres consultas en total, no una por
    venta: un sábado con 200 tickets no debe tardar en abrir.
    """
    from sqlalchemy.orm import selectinload

    from zyra.core.formatting import day_range
    from zyra.data.models import User

    start, end = day_range(day or _dt.date.today())
    with session_scope() as session:
        sales = (
            session.query(Sale)
            .options(selectinload(Sale.items).joinedload(SaleItem.product))
            .filter(Sale.date >= start, Sale.date <= end)
            .order_by(Sale.date.desc())
            .all()
        )
        user_ids = {s.user_id for s in sales if s.user_id}
        names = (
            dict(session.query(User.id, User.name).filter(User.id.in_(user_ids)).all())
            if user_ids
            else {}
        )
        return [
            DaySale(
                id=sale.id,
                date=sale.date,
                total=float(sale.total or 0),
                method=sale.payment_method or "efectivo",
                user_name=names.get(sale.user_id, "—"),
                lines=[
                    DaySaleLine(
                        name=item.product.name if item.product else "—",
                        quantity=float(item.quantity or 0),
                        unit_price=float(item.unit_price or 0),
                        subtotal=float(item.subtotal or 0),
                    )
                    for item in sale.items
                ],
            )
            for sale in sales
        ]
