"""Carrito y registro de ventas."""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import func

from zyra.core.discounts import Discount, DiscountError, allocate
from zyra.core.money import diff_pesos, from_cents, line_cents, line_pesos, sum_pesos, to_cents, to_milli
from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Customer, Loan, Product, Sale, SaleItem
from zyra.data.models.sales import PAYMENT_CREDIT, PAYMENT_METHODS, SALE_CANCELLED


class SaleError(Exception):
    """Error al cobrar (carrito vacío, sin stock, cliente faltante...)."""


@dataclass
class CartLine(Serializable):
    product_id: int
    barcode: str
    name: str
    price: float
    #: None = costo desconocido: la línea cuenta como ingreso pero no entra en la utilidad conocida.
    cost: float | None
    quantity: float = 1.0
    stock: float = 0.0
    #: Descuento propio de esta línea (% o $). El del carrito completo vive en `Cart.discount`.
    discount: Discount | None = None

    @property
    def gross(self) -> float:
        """Importe a precio de lista, sin descuentos."""
        return from_cents(self.gross_cents)

    @property
    def gross_cents(self) -> int:
        return line_cents(to_cents(self.price), to_milli(self.quantity))

    @property
    def subtotal_cents(self) -> int:
        """Importe tras el descuento de la línea (aún sin el del carrito)."""
        gross = self.gross_cents
        if self.discount is None:
            return gross
        try:
            return gross - self.discount.cents_off(gross)
        except DiscountError:
            # Cambió la cantidad o el precio y el descuento ya no cabe: se quita en vez de dejar el carrito roto.
            self.discount = None
            return gross

    @property
    def subtotal(self) -> float:
        return from_cents(self.subtotal_cents)  # en centavos enteros: lo que se cobra es lo que se suma


@dataclass
class Cart(Serializable):
    """Carrito en memoria de una pestaña del POS.

    Antes era una lista de dicts manipulada directamente por el widget; mover
    las reglas aquí permite probar "agregar el mismo producto dos veces suma
    cantidades" sin abrir una ventana.
    """

    lines: list[CartLine] = field(default_factory=list)
    #: Descuento a toda la cuenta, aplicado sobre lo que queda tras los descuentos de las líneas.
    discount: Discount | None = None

    @property
    def subtotal(self) -> float:
        """Suma de las líneas tras sus propios descuentos, antes del descuento del carrito."""
        return from_cents(self._subtotal_cents())

    def _subtotal_cents(self) -> int:
        return sum(line.subtotal_cents for line in self.lines)

    @property
    def cart_discount(self) -> float:
        return from_cents(self._cart_off_cents())

    def _cart_off_cents(self) -> int:
        if self.discount is None:
            return 0
        base = self._subtotal_cents()
        try:
            return self.discount.cents_off(base) if base > 0 else 0
        except DiscountError:
            self.discount = None  # la cuenta bajó (se quitó algo) y el descuento ya no cabe
            return 0

    @property
    def total(self) -> float:
        return from_cents(self._subtotal_cents() - self._cart_off_cents())

    @property
    def total_discount(self) -> float:
        """Todo lo que se descontó: líneas más carrito."""
        return from_cents(sum(line.gross_cents for line in self.lines) - (self._subtotal_cents() - self._cart_off_cents()))

    def net_cents(self) -> list[int]:
        """Lo que realmente se cobra por cada línea: su importe con descuento propio menos su parte del descuento al carrito."""
        bases = [line.subtotal_cents for line in self.lines]
        off = self._cart_off_cents()
        if not bases or off == 0:
            return bases
        return [b - s for b, s in zip(bases, allocate(off, bases))]

    def set_line_discount(self, index: int, discount: Discount | None) -> None:
        """Descuento a una sola línea (`None` lo quita). Lanza `SaleError` si dejaría la línea en cero."""
        line = self.lines[index]
        if discount is not None:
            try:
                discount.cents_off(line.gross_cents)
            except DiscountError as exc:
                raise SaleError(str(exc)) from exc
        line.discount = discount

    def set_discount(self, discount: Discount | None) -> None:
        """Descuento a toda la cuenta (`None` lo quita)."""
        if discount is not None:
            base = self._subtotal_cents()
            if base <= 0:
                raise SaleError("Agregue artículos antes de dar un descuento.")
            try:
                discount.cents_off(base)
            except DiscountError as exc:
                raise SaleError(str(exc)) from exc
        self.discount = discount

    @property
    def item_count(self) -> float:
        return sum(line.quantity for line in self.lines)

    def add(self, product, quantity: float = 1.0) -> CartLine:
        if not math.isfinite(quantity) or quantity <= 0:
            raise SaleError("La cantidad debe ser mayor que cero.")
        for line in self.lines:
            if line.product_id == product.id:
                line.quantity += quantity
                return line
        line = CartLine(
            product_id=product.id,
            barcode=product.barcode,
            name=product.name,
            price=product.sale_price,
            cost=product.cost_price if getattr(product, "cost_known", True) else None,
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
        self.discount = None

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

    if cart.is_empty():
        raise SaleError("Agregue artículos antes de cobrar.")

    method = method.strip().lower()
    if method not in PAYMENT_METHODS:
        raise SaleError("El método de pago no está reconocido.")
    for line in cart.lines:
        if not math.isfinite(line.quantity) or line.quantity <= 0:
            raise SaleError("La cantidad debe ser mayor que cero.")
        if not math.isfinite(line.price) or line.price <= 0:
            raise SaleError("El precio de venta debe ser mayor que cero.")
        if line.cost is not None and (not math.isfinite(line.cost) or line.cost < 0):
            raise SaleError("El costo del producto no es válido.")
    total = cart.total
    if not math.isfinite(total) or total <= 0:
        raise SaleError("El total de la venta no es válido.")
    if not math.isfinite(paid) or paid < 0:
        raise SaleError("El monto recibido no es válido.")

    if method == PAYMENT_CREDIT:
        auth_service.require("crear_fiado")
        if not customer_name.strip():
            raise SaleError("Un fiado necesita el nombre del cliente.")
        if paid != 0:
            raise SaleError("Un fiado no registra dinero recibido; registre un abono después.")

    change = max(0.0, diff_pesos(paid, total)) if method == "efectivo" else 0.0  # centavos exactos: 50 - 40.2 = 9.8
    if method == "efectivo" and to_cents(paid) < to_cents(total):
        raise SaleError("El monto recibido es menor al total.")

    with session_scope(write=True) as session:
        if get_settings().require_open_register:
            from zyra.services import cash_service

            cash_service.require_open(session)
        sale = Sale(
            folio=_next_folio(session),
            total=total,
            discount_amount=cart.total_discount,
            payment=paid,
            change=change,
            payment_method=method,
            notes=notes,
            register=register,
            user_id=auth_service.current_user_id(),
        )
        session.add(sale)
        session.flush()

        nets = cart.net_cents()
        for line, net in zip(cart.lines, nets):
            product = session.get(Product, line.product_id)
            if product is None or not product.active:
                raise SaleError("Un producto del ticket ya no está disponible. Revise el carrito.")
            session.add(
                SaleItem(
                    sale_id=sale.id,
                    product_id=line.product_id,
                    code=line.barcode,  # snapshot: lo que se vendió, con el nombre y código de ese momento
                    name=line.name,
                    quantity=line.quantity,
                    list_price=line.price,
                    # Lo que de verdad se cobró por unidad; es el precio de lista si no hubo descuento.
                    unit_price=line.price if net == line.gross_cents else from_cents(round(net * 1000 / to_milli(line.quantity))),
                    discount_amount=from_cents(line.gross_cents - net),
                    unit_cost=line.cost,
                    subtotal=from_cents(net),
                )
            )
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
        # Si esta venta agotó el stock viejo, el precio pendiente cambia en
        # la misma transacción. Si falla, también se revierte la venta.
        from zyra.services.stock_service import apply_pending_price_changes

        apply_pending_price_changes(session)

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


def _next_folio(session) -> int:
    """Siguiente folio consecutivo. Cuenta TAMBIÉN las ventas canceladas: un folio nunca se reutiliza.

    Se llama dentro de la transacción de escritura (`BEGIN IMMEDIATE`), así que dos cobros simultáneos no obtienen el mismo.
    """
    last = session.query(func.max(Sale.folio)).execution_options(include_cancelled=True).scalar()
    return int(last or 0) + 1


def cancel_sale(sale_id: int, reason: str) -> None:
    """Cancela una venta: conserva su folio e historial, devuelve el stock y la saca de todos los totales.

    No se puede cancelar una venta con devoluciones (el dinero ya se movió por otra vía) ni una venta a fiado (hay que
    resolverla desde Fiados, donde está el crédito y sus abonos).
    """
    from zyra.core.text import clean
    from zyra.data.base import utcnow
    from zyra.data.models import Refund
    from zyra.data.models.stock import MOVE_RETURN, StockEntry
    from zyra.services import auth_service

    session_user = auth_service.require("cancelar_venta")
    reason = clean(reason)
    if not reason:
        raise SaleError("Escriba por qué se cancela la venta.")

    with session_scope(write=True) as db:
        sale = db.query(Sale).execution_options(include_cancelled=True).filter(Sale.id == sale_id).first()
        if sale is None:
            raise SaleError("Esa venta ya no existe.")
        if sale.status == SALE_CANCELLED:
            raise SaleError("Esa venta ya estaba cancelada.")
        if sale.payment_method == PAYMENT_CREDIT:
            raise SaleError("Una venta a fiado se resuelve desde Fiados, no se cancela aquí.")
        if db.query(Refund.id).filter(Refund.sale_id == sale_id).first() is not None:
            raise SaleError("Esa venta ya tiene devoluciones; no se puede cancelar.")

        for item in sale.items:
            product = db.get(Product, item.product_id) if item.product_id is not None else None
            if product is None:
                continue  # producto común o borrado: no hay existencias que regresar
            before = product.stock or 0.0
            product.stock = before + item.quantity
            db.add(
                StockEntry(
                    product_id=product.id,
                    user_id=session_user.user_id,
                    move_type=MOVE_RETURN,
                    quantity=item.quantity,
                    unit_cost=item.unit_cost,
                    stock_before=before,
                    stock_after=product.stock,
                    notes=f"Venta #{sale.folio or sale.id} cancelada: {reason}",
                    reason="venta_cancelada",
                )
            )
        sale.status = SALE_CANCELLED
        sale.cancelled_at = utcnow()
        sale.cancel_reason = reason
        folio = sale.folio or sale.id

    from zyra.data.models.audit import AUDIT_SALE_VOID
    from zyra.services import audit_service

    audit_service.record(AUDIT_SALE_VOID, f"Venta #{folio}: {reason}", target_type="venta", target_id=sale_id)
    logger.info(f"Venta #{folio} cancelada: {reason}")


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
                        name=item.display_name,
                        quantity=float(item.quantity or 0),
                        unit_price=float(item.unit_price or 0),
                        subtotal=float(item.subtotal or 0),
                    )
                    for item in sale.items
                ],
            )
            for sale in sales
        ]
