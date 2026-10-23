"""Movimientos de inventario y cambios de precio.

Todo lo que sube o baja el stock fuera de una venta queda aquí, **firmado con
el usuario que lo hizo**. Ese es el punto: si el inventario no cuadra, se puede
ver quién lo movió y cuándo. Sin esta bitácora, un ajuste manual es
indistinguible de una merma real.
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow
from zyra.data.types import Money, Quantity

#: Tipos de movimiento.
MOVE_PURCHASE = "compra"  # llegó mercancía del proveedor
MOVE_ADJUST = "ajuste"  # conteo físico, corrección
MOVE_LOSS = "merma"  # se rompió, caducó, se perdió
MOVE_RETURN = "devolucion"  # el cliente devolvió
MOVE_INITIAL = "inicial"  # existencia con la que arrancó un producto (sobre todo al migrar de otro sistema)

MOVE_LABELS = {
    MOVE_PURCHASE: "Compra a proveedor",
    MOVE_ADJUST: "Ajuste de inventario",
    MOVE_LOSS: "Merma",
    MOVE_RETURN: "Devolución de cliente",
    MOVE_INITIAL: "Existencia inicial",
}

#: Motivos de lista (un código estable, no texto libre: en Eleventa había 20 variantes del mismo motivo, con errores de
#: ortografía). El detalle que haga falta va aparte, en `notes`. Cada tipo de movimiento acepta solo los suyos.
REASON_PURCHASE = "compra"
REASON_COUNT = "conteo"
REASON_CAPTURE_ERROR = "error_captura"
REASON_BROKEN = "roto"
REASON_EXPIRED = "caducado"
REASON_THEFT = "robo_o_perdida"
REASON_OWN_USE = "consumo_propio"
REASON_CUSTOMER = "cliente"
REASON_SALE_CANCELLED = "venta_cancelada"
REASON_INITIAL = "inicial"
REASON_OTHER = "otro"

REASON_LABELS = {
    REASON_PURCHASE: "Compra a proveedor",
    REASON_COUNT: "Conteo físico",
    REASON_CAPTURE_ERROR: "Error de captura",
    REASON_BROKEN: "Se rompió",
    REASON_EXPIRED: "Caducó",
    REASON_THEFT: "Robo o pérdida",
    REASON_OWN_USE: "Consumo propio",
    REASON_CUSTOMER: "Devolución de cliente",
    REASON_SALE_CANCELLED: "Venta cancelada",
    REASON_INITIAL: "Existencia inicial",
    REASON_OTHER: "Otro",
}

#: Motivos permitidos por tipo de movimiento; el primero es el que se usa si no se indica ninguno.
MOVE_REASONS = {
    MOVE_PURCHASE: (REASON_PURCHASE,),
    MOVE_ADJUST: (REASON_COUNT, REASON_CAPTURE_ERROR, REASON_OTHER),
    MOVE_LOSS: (REASON_BROKEN, REASON_EXPIRED, REASON_THEFT, REASON_OWN_USE, REASON_OTHER),
    MOVE_RETURN: (REASON_CUSTOMER, REASON_SALE_CANCELLED, REASON_OTHER),
    MOVE_INITIAL: (REASON_INITIAL,),
}

#: Qué hacer con el precio de venta al registrar una entrada más cara.
PRICE_KEEP = "mantener"  # no tocar el precio
PRICE_ALL = "todo"  # sube ya, también para el stock viejo
PRICE_NEW_ONLY = "nuevo"  # sube cuando se acabe el stock viejo

PRICE_STRATEGY_LABELS = {
    PRICE_KEEP: "Dejar el precio como está",
    PRICE_ALL: "Subir el precio a todo el stock, desde ya",
    PRICE_NEW_ONLY: "Subir sólo cuando se acabe el stock actual",
}


class StockEntry(Base):
    """Un movimiento de inventario."""

    __tablename__ = "stock_entries"
    # La bitácora se consulta por producto ("historial de este artículo") y
    # cronológicamente ("qué se movió esta semana").
    __table_args__ = (Index("ix_stock_entries_product_date", "product_id", "date"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    move_type = Column(String, default=MOVE_PURCHASE, index=True)
    #: Positiva en compras y devoluciones, negativa en mermas.
    quantity = Column(Quantity, nullable=False)
    unit_cost = Column(Money, nullable=True)  # NULL = costo desconocido

    #: Stock antes y después. Guardarlos permite reconstruir la historia aunque
    #: después alguien edite el producto a mano.
    stock_before = Column(Quantity, default=0.0)
    stock_after = Column(Quantity, default=0.0)

    date = Column(DateTime, default=utcnow, index=True)
    supplier = Column(String, default="")
    invoice = Column(String, default="")
    notes = Column(String, default="")
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)
    #: Motivo de lista (ver `MOVE_REASONS`). Si no se indica, el primero de su tipo.
    reason = Column(
        String,
        nullable=True,
        index=True,
        default=lambda ctx: MOVE_REASONS.get(ctx.get_current_parameters().get("move_type"), (REASON_OTHER,))[0],
    )

    product = relationship("Product", back_populates="stock_entries")
    user = relationship("User")

    @property
    def total_cost(self) -> float:
        return (self.quantity or 0) * (self.unit_cost or 0)

    @property
    def move_label(self) -> str:
        return MOVE_LABELS.get(self.move_type, self.move_type)

    @property
    def reason_label(self) -> str:
        return REASON_LABELS.get(self.reason or "", self.reason or "—")


class PriceChange(Base):
    """Historial de precios.

    Sirve para dos cosas: explicarle al cliente por qué algo subió, y ver si
    una subida de precio tumbó las ventas de un producto.
    """

    __tablename__ = "price_changes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id"), index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    old_sale_price = Column(Money, default=0.0)
    new_sale_price = Column(Money, default=0.0)
    old_cost_price = Column(Money, default=0.0)
    new_cost_price = Column(Money, default=0.0)

    strategy = Column(String, default=PRICE_ALL)
    #: True cuando el cambio se aplicó solo, al agotarse el stock viejo.
    applied_automatically = Column(Integer, default=0)

    date = Column(DateTime, default=utcnow, index=True)
    reason = Column(String, default="")

    product = relationship("Product")
    user = relationship("User")

    @property
    def change_pct(self) -> float:
        if not self.old_sale_price:
            return 0.0
        return (self.new_sale_price - self.old_sale_price) / self.old_sale_price * 100
