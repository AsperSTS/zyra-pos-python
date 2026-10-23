"""Devoluciones de mercancía.

El caso de todos los días: el cliente regresa con el ticket y un producto que
no le sirvió. Antes no había forma de registrarlo, así que se resolvía sacando
dinero del cajón "a mano": el corte no cuadraba y el inventario tampoco.

## Reglas

- Se devuelve **por renglón y por cantidad**: se puede regresar 1 de las 3
  piezas que llevó. Nunca más de lo que compró menos lo ya devuelto.
- La venta **no se modifica**. La devolución es un documento aparte con su
  fecha, su motivo y quién la autorizó (ver `data/models/returns.py`).
- **La mercancía vuelve al inventario**, salvo que se marque que llegó rota.
- Si se devuelve en efectivo y hay caja abierta, **sale del cajón** como un
  movimiento con motivo: así el corte sigue cuadrando.
- De un **fiado**, lo devuelto se abona al crédito en vez de entregar dinero:
  el cliente no ha pagado todavía.
"""

from __future__ import annotations

import datetime as _dt
import math
from contextlib import nullcontext
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from zyra.core.money import diff_pesos, from_cents, line_pesos, sum_pesos, to_cents, to_milli
from zyra.core.serialization import Serializable
from zyra.core.text import clean
from zyra.data.database import session_scope
from zyra.data.models import Loan, Product, Refund, RefundItem, Sale, SaleItem
from zyra.data.models.returns import (
    REFUND_CASH,
    REFUND_METHOD_LABELS,
    REFUND_OTHER,
    REFUND_REASON_LABELS,
    REFUND_SAME_METHOD,
)
from zyra.data.models.sales import PAYMENT_CASH, PAYMENT_CREDIT
from zyra.services import auth_service

#: Después de esto, una devolución ya no es "el cliente se arrepintió": se
#: revisa a mano. No bloquea, sólo avisa.
STALE_DAYS = 30


class ReturnError(Exception):
    """No se puede registrar la devolución."""


@dataclass(frozen=True)
class RefundableLine(Serializable):
    """Un renglón de la venta y cuánto de él se puede devolver todavía."""

    sale_item_id: int
    product_id: int
    name: str
    quantity: float
    refunded: float
    unit_price: float
    unit_cost: float | None  # None = costo desconocido
    #: Lo que se cobró por TODO el renglón (con descuentos) y lo que ya se devolvió en dinero. Una devolución regresa lo
    #: pagado, no el precio de lista: si hubo 20 % de descuento, se devuelve el 80 %.
    paid: float = 0.0
    refunded_amount: float = 0.0

    @property
    def available(self) -> float:
        return round(self.quantity - self.refunded, 3)

    @property
    def subtotal(self) -> float:
        return self.paid

    def amount_for(self, quantity: float) -> float:
        """Dinero que corresponde a devolver `quantity` de este renglón.

        Es proporcional a lo pagado, en centavos enteros. Al devolver todo lo que queda se regresa EXACTAMENTE lo que
        falta (pagado menos ya devuelto), para que el redondeo de devoluciones parciales no pierda ni regale centavos.
        """
        paid, done = to_cents(self.paid), to_cents(self.refunded_amount)
        qty, left, asked = to_milli(self.quantity), to_milli(self.available), to_milli(quantity)
        if qty <= 0 or asked <= 0:
            return 0.0
        if asked >= left:
            return from_cents(max(0, paid - done))
        return from_cents((paid * asked * 2 + qty) // (2 * qty))  # mitad hacia arriba


@dataclass(frozen=True)
class SaleForReturn(Serializable):
    """La venta como se necesita para devolver algo de ella."""

    sale_id: int
    date: _dt.datetime
    total: float
    method: str
    customer_name: str
    refunded_total: float
    lines: list[RefundableLine] = field(default_factory=list)

    @property
    def days_old(self) -> int:
        return (_dt.date.today() - self.date.date()).days

    @property
    def is_stale(self) -> bool:
        return self.days_old > STALE_DAYS

    @property
    def fully_refunded(self) -> bool:
        return all(line.available <= 0 for line in self.lines)


@dataclass(frozen=True)
class RefundRow(Serializable):
    id: int
    sale_id: int
    date: _dt.datetime
    total: float
    method: str
    method_label: str
    reason: str
    user_name: str
    restocked: bool
    reason_code: str = REFUND_OTHER

    @property
    def reason_label(self) -> str:
        return REFUND_REASON_LABELS.get(self.reason_code, self.reason_code)


def sale_for_return(sale_id: int, db: Session | None = None) -> SaleForReturn:
    """La venta con lo que queda por devolver de cada renglón."""
    with (session_scope() if db is None else nullcontext(db)) as db:
        sale = (
            db.query(Sale)
            .options(selectinload(Sale.items).selectinload(SaleItem.product))
            .filter(Sale.id == sale_id)
            .first()
        )
        if sale is None:
            raise ReturnError("Esa venta ya no existe.")

        refunded_by_item = dict(
            db.query(RefundItem.sale_item_id, func.sum(RefundItem.quantity))
            .join(Refund, Refund.id == RefundItem.refund_id)
            .filter(Refund.sale_id == sale_id)
            .group_by(RefundItem.sale_item_id)
            .all()
        )
        refunded_money = dict(
            db.query(RefundItem.sale_item_id, func.sum(RefundItem.subtotal))
            .join(Refund, Refund.id == RefundItem.refund_id)
            .filter(Refund.sale_id == sale_id)
            .group_by(RefundItem.sale_item_id)
            .all()
        )
        refunded_total = (
            db.query(func.coalesce(func.sum(Refund.total), 0.0)).filter(Refund.sale_id == sale_id).scalar() or 0.0
        )
        return SaleForReturn(
            sale_id=sale.id,
            date=sale.date,
            total=float(sale.total or 0.0),
            method=sale.payment_method or PAYMENT_CASH,
            customer_name=sale.customer.name if sale.customer_id and sale.customer else "",
            refunded_total=float(refunded_total),
            lines=[
                RefundableLine(
                    sale_item_id=item.id,
                    product_id=item.product_id,
                    name=item.display_name,
                    quantity=float(item.quantity or 0.0),
                    refunded=float(refunded_by_item.get(item.id) or 0.0),
                    unit_price=float(item.unit_price or 0.0),
                    unit_cost=None if item.unit_cost is None else float(item.unit_cost),
                    paid=float(item.subtotal or 0.0),
                    refunded_amount=float(refunded_money.get(item.id) or 0.0),
                )
                for item in sale.items
            ],
        )


def register_refund(
    sale_id: int,
    quantities: dict[int, float],
    reason: str = "",
    restock: bool = True,
    method: str | None = None,
    when: _dt.datetime | None = None,
    reason_code: str = REFUND_OTHER,
) -> RefundRow:
    """Devuelve las cantidades indicadas (`{sale_item_id: cantidad}`)."""
    session_user = auth_service.require("cancelar_venta")

    try:
        values = {int(k): float(v) for k, v in quantities.items()}
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReturnError("Las cantidades de devolución no son válidas.") from exc
    if any(not math.isfinite(v) or v < 0 for v in values.values()):
        raise ReturnError("Las cantidades de devolución no son válidas.")
    pedido = {k: round(v, 3) for k, v in values.items() if round(v, 3) > 0}
    if not pedido:
        raise ReturnError("Elija qué se devuelve y cuánto.")
    if method is not None and method not in REFUND_METHOD_LABELS:
        raise ReturnError("El método de devolución no está reconocido.")
    if reason_code not in REFUND_REASON_LABELS:
        raise ReturnError("El motivo de la devolución no está en la lista.")

    with session_scope(write=True) as db:
        venta = sale_for_return(sale_id, db)
        disponibles = {line.sale_item_id: line for line in venta.lines}
        for item_id, cantidad in pedido.items():
            line = disponibles.get(item_id)
            if line is None:
                raise ReturnError("Ese renglón no es de esta venta.")
            if cantidad > line.available + 0.0005:
                raise ReturnError(
                    f"De {line.name} sólo quedan {line.available:g} por devolver "
                    f"(se llevó {line.quantity:g})."
                )

        importes = {i: disponibles[i].amount_for(q) for i, q in pedido.items()}
        total = sum_pesos(*importes.values())
        costo = sum_pesos(*(line_pesos(disponibles[i].unit_cost, q) for i, q in pedido.items() if disponibles[i].unit_cost is not None))
        if total <= 0:
            raise ReturnError("La devolución no puede ser de cero.")
        es_fiado = venta.method == PAYMENT_CREDIT
        metodo = REFUND_SAME_METHOD if es_fiado else (
            method or (REFUND_CASH if venta.method == PAYMENT_CASH else REFUND_SAME_METHOD)
        )
        refund = Refund(
            date=when or _dt.datetime.now(),
            sale_id=sale_id,
            total=total,
            cost=costo,
            method=metodo,
            reason=clean(reason),
            reason_code=reason_code,
            restocked=bool(restock),
            user_id=session_user.user_id,
            user_name=session_user.name,
        )
        db.add(refund)
        db.flush()

        for item_id, cantidad in pedido.items():
            line = disponibles[item_id]
            db.add(
                RefundItem(
                    refund_id=refund.id,
                    sale_item_id=item_id,
                    product_id=line.product_id,
                    quantity=cantidad,
                    unit_price=line.unit_price,
                    unit_cost=line.unit_cost,
                    subtotal=importes[item_id],
                )
            )
            if restock and line.product_id is not None:
                product = db.get(Product, line.product_id)
                if product is not None:
                    product.stock = (product.stock or 0.0) + cantidad

        if es_fiado:
            _discount_from_loan(db, sale_id, total)
        elif metodo == REFUND_CASH:
            _take_from_drawer(db, total, sale_id)
        refund_id = refund.id

    from zyra.data.models.audit import AUDIT_REFUND
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_REFUND,
        f"Venta #{sale_id}: {total:.2f}" + (f" — {reason}" if reason else ""),
        target_type="venta",
        target_id=sale_id,
    )
    logger.info(f"Devolución #{refund_id} de la venta #{sale_id} por {total:.2f}")
    return RefundRow(
        id=refund_id,
        sale_id=sale_id,
        date=when or _dt.datetime.now(),
        total=total,
        method=metodo,
        method_label=REFUND_METHOD_LABELS.get(metodo, metodo),
        reason=clean(reason),
        user_name=session_user.name,
        restocked=bool(restock),
        reason_code=reason_code,
    )


def _discount_from_loan(db, sale_id: int, total: float) -> None:
    """En un fiado, la devolución baja lo que el cliente debe."""
    loan = db.query(Loan).filter(Loan.sale_id == sale_id).first()
    if loan is None:
        raise ReturnError("No se encontró el crédito de esta venta.")
    pending = diff_pesos(loan.amount or 0.0, loan.amount_paid or 0.0)
    if to_cents(total) > to_cents(pending):
        raise ReturnError(
            "La devolución supera el saldo pendiente del fiado. "
            "El reembolso de abonos recibidos todavía no está implementado."
        )
    loan.amount = max(0.0, diff_pesos(loan.amount or 0.0, total))
    if to_cents(loan.amount) <= to_cents(loan.amount_paid or 0.0):
        loan.amount_paid = loan.amount
        loan.is_paid = True
        loan.date_paid = _dt.datetime.now()
        loan.next_due_date = None


def _take_from_drawer(db: Session, total: float, sale_id: int) -> None:
    """Documento, stock y salida de efectivo se confirman juntos."""
    from zyra.data.models.cash import CASH_OUT
    from zyra.services import cash_service

    try:
        cash_service._record_operation_movement(db, total, CASH_OUT, f"Devolución de la venta #{sale_id}")
    except cash_service.CashError as exc:
        raise ReturnError(str(exc)) from exc


# ── Consultas ────────────────────────────────────────────────────────────


def list_refunds(limit: int = 100, since: _dt.datetime | None = None) -> list[RefundRow]:
    with session_scope() as db:
        query = db.query(Refund)
        if since is not None:
            query = query.filter(Refund.date >= since)
        rows = query.order_by(Refund.date.desc()).limit(limit).all()
        return [
            RefundRow(
                id=r.id,
                sale_id=r.sale_id,
                date=r.date,
                total=float(r.total or 0.0),
                method=r.method or REFUND_CASH,
                method_label=REFUND_METHOD_LABELS.get(r.method or REFUND_CASH, r.method or ""),
                reason=r.reason or "",
                user_name=r.user_name or "",
                restocked=bool(r.restocked),
                reason_code=r.reason_code or REFUND_OTHER,
            )
            for r in rows
        ]


@dataclass(frozen=True)
class RefundLineRow(Serializable):
    sale_item_id: int
    name: str
    quantity: float
    amount: float


def refund_lines(refund_id: int) -> list[RefundLineRow]:
    """Los renglones de una devolución: qué se devolvió, cuánto y por cuánto dinero."""
    with session_scope() as db:
        rows = (
            db.query(RefundItem, SaleItem)
            .join(SaleItem, SaleItem.id == RefundItem.sale_item_id)
            .filter(RefundItem.refund_id == refund_id)
            .order_by(RefundItem.id)
            .all()
        )
        return [
            RefundLineRow(item.id, line.display_name, float(item.quantity or 0.0), float(item.subtotal or 0.0))
            for item, line in rows
        ]


def refunded_totals(start: _dt.datetime, end: _dt.datetime) -> tuple[float, float]:
    """(dinero devuelto, costo devuelto) del rango. Para reportes."""
    with session_scope() as db:
        total, cost = (
            db.query(
                func.coalesce(func.sum(Refund.total), 0.0),
                func.coalesce(func.sum(Refund.cost), 0.0),
            )
            .filter(Refund.date >= start, Refund.date <= end)
            .one()
        )
    return float(total or 0.0), float(cost or 0.0)


def refunds_by_day(start: _dt.datetime, end: _dt.datetime) -> dict[_dt.date, tuple[float, float]]:
    """{día: (devuelto, costo devuelto)} para restarlo en el reporte."""
    day = func.date(Refund.date)
    with session_scope() as db:
        rows = (
            db.query(day, func.coalesce(func.sum(Refund.total), 0.0), func.coalesce(func.sum(Refund.cost), 0.0))
            .filter(Refund.date >= start, Refund.date <= end)
            .group_by(day)
            .all()
        )
    return {_dt.date.fromisoformat(key): (float(total or 0.0), float(cost or 0.0)) for key, total, cost in rows}
