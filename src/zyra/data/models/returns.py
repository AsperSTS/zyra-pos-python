"""Devoluciones: el cliente regresa mercancía y se le devuelve su dinero.

Se guardan como **documento aparte**, no borrando la venta ni bajándole el
total. Dos razones:

- El ticket que se llevó el cliente sigue existiendo tal cual se cobró; si la
  venta cambiara sola, el corte de ese día dejaría de cuadrar contra los
  tickets impresos.
- Una devolución tiene su propia fecha, su motivo y quién la autorizó: casi
  siempre es un día distinto al de la venta.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow
from zyra.data.types import Money, Quantity

#: Cómo se le regresó el dinero al cliente.
REFUND_CASH = "efectivo"
REFUND_CREDIT_NOTE = "nota_credito"  # saldo a favor / cambio por otro producto
REFUND_SAME_METHOD = "mismo_metodo"  # se reversó la tarjeta o transferencia

REFUND_METHOD_LABELS = {
    REFUND_CASH: "Efectivo del cajón",
    REFUND_SAME_METHOD: "Por donde pagó",
    REFUND_CREDIT_NOTE: "Cambio por otro producto",
}


#: Por qué se devuelve: una lista corta, no texto libre (así se puede contar cuántas son por mercancía dañada).
REFUND_REGRET = "arrepentido"
REFUND_DAMAGED = "danado"
REFUND_CHARGE_ERROR = "error_cobro"
REFUND_WRONG_ITEM = "equivocado"
REFUND_EXPIRED = "caducado"
REFUND_OTHER = "otro"

REFUND_REASON_LABELS = {
    REFUND_REGRET: "Se arrepintió o no le gustó",
    REFUND_DAMAGED: "Llegó dañado o defectuoso",
    REFUND_CHARGE_ERROR: "Error al cobrar",
    REFUND_WRONG_ITEM: "Se llevó otro producto",
    REFUND_EXPIRED: "Estaba caducado",
    REFUND_OTHER: "Otro",
}


class Refund(Base):
    __tablename__ = "refunds"
    # Se consulta por fecha (reportes, corte) y por venta ("¿ya devolvieron
    # algo de este ticket?").
    __table_args__ = (Index("ix_refunds_date_sale", "date", "sale_id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(DateTime, default=utcnow, index=True, nullable=False)
    sale_id = Column(Integer, ForeignKey("sales.id"), index=True, nullable=False)
    total = Column(Money, nullable=False)
    #: Costo de lo devuelto, congelado como en la venta: sin esto la utilidad
    #: del período quedaría mal al restar la devolución.
    cost = Column(Money, default=0.0)
    method = Column(String, default=REFUND_CASH)
    reason = Column(String, default="")  # nota libre con el detalle
    #: Motivo de lista (`REFUND_REASON_LABELS`); `reason` queda como nota.
    reason_code = Column(String, nullable=False, default=REFUND_OTHER, index=True)
    #: False cuando la mercancía volvió rota y no se puede revender.
    restocked = Column(Boolean, default=True)
    #: True en las devoluciones migradas de un sistema que no guardó el detalle de líneas (solo el total).
    without_lines = Column(Boolean, nullable=False, default=False)
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_name = Column(String, default="")

    items = relationship("RefundItem", back_populates="refund", cascade="all, delete-orphan")
    sale = relationship("Sale")

    def __repr__(self) -> str:
        return f"<Refund #{self.id} venta {self.sale_id} {self.total:.2f}>"


class RefundItem(Base):
    __tablename__ = "refund_items"
    __table_args__ = (Index("ix_refund_items_sale_item", "sale_item_id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    refund_id = Column(Integer, ForeignKey("refunds.id"), index=True)
    #: De qué renglón de la venta viene: así se sabe cuánto queda por devolver.
    sale_item_id = Column(Integer, ForeignKey("sale_items.id"), index=True)
    product_id = Column(Integer, ForeignKey("products.id"), index=True)
    quantity = Column(Quantity, nullable=False)
    unit_price = Column(Money, nullable=False)
    unit_cost = Column(Money, nullable=True)  # NULL = costo desconocido
    subtotal = Column(Money, nullable=False)

    refund = relationship("Refund", back_populates="items")
