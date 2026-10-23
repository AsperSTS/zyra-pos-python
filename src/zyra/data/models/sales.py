"""Ventas y sus renglones."""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy import event
from sqlalchemy.orm import Session, relationship, with_loader_criteria

from zyra.core.money import line_pesos, sum_pesos
from zyra.data.base import Base, utcnow
from zyra.data.types import Money, Quantity

PAYMENT_CASH = "efectivo"
PAYMENT_CARD = "tarjeta"
PAYMENT_TRANSFER = "transferencia"
PAYMENT_CREDIT = "fiado"

PAYMENT_METHODS = (PAYMENT_CASH, PAYMENT_CARD, PAYMENT_TRANSFER, PAYMENT_CREDIT)

#: Una venta no se borra jamás: se cancela. Conserva su folio y su historia, pero sale de todos los totales.
SALE_CLOSED = "cerrada"
SALE_CANCELLED = "cancelada"


class Sale(Base):
    __tablename__ = "sales"
    # Casi todo lo que se consulta de ventas es "en este rango de fechas":
    # dashboard, reportes, insights y corte de caja. Sin este índice, cada
    # pantalla recorre la tabla completa.
    __table_args__ = (
        Index("ix_sales_date_user", "date", "user_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(DateTime, default=utcnow, index=True)
    total = Column(Money, nullable=False)
    #: Descuento total de la venta (líneas + carrito), ya restado de `total`. Sirve para saber cuánto se regaló.
    discount_amount = Column(Money, nullable=False, default=0.0)
    payment = Column(Money, default=0.0)
    change = Column(Money, default=0.0)
    payment_method = Column(String, default=PAYMENT_CASH)
    notes = Column(String, default="")
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)
    #: Quién cobró. Necesario para el corte de caja por cajero y para saber a
    #: quién preguntarle si una venta sale rara.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    #: En qué caja/carrito se hizo (1-4). Útil si después hay varias terminales.
    register = Column(Integer, default=1)
    external_id = Column(String, index=True, nullable=True)
    #: Quién cobró, como texto: al migrar de otro sistema no se crean cuentas de usuario.
    cashier_name = Column(String, nullable=False, default="")
    #: Número consecutivo de la venta. Nunca se reutiliza: una venta cancelada conserva el suyo, así que un hueco en la
    #: numeración significa que algo se borró, y eso no debe pasar.
    folio = Column(Integer, index=True, nullable=True)
    status = Column(String, nullable=False, default=SALE_CLOSED, index=True)
    cancelled_at = Column(DateTime, nullable=True)
    cancel_reason = Column(String, default="")

    items = relationship(
        "SaleItem", back_populates="sale", cascade="all, delete-orphan"
    )
    #: Sólo en fiados. Lo usa la devolución para saber a quién se le abona.
    customer = relationship("Customer")

    @property
    def is_cancelled(self) -> bool:
        return self.status == SALE_CANCELLED

    def __repr__(self) -> str:
        return f"<Sale #{self.id} {self.total:.2f}>"


class SaleItem(Base):
    __tablename__ = "sale_items"
    # `sale_id` y `product_id` ya traen su índice simple por `index=True`.
    # Este compuesto sirve al caso "qué tanto se ha vendido de este producto",
    # que es la consulta de los insights y del top de productos: resuelve el
    # filtro y el join sin tocar la tabla.
    __table_args__ = (Index("ix_sale_items_product_sale", "product_id", "sale_id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    sale_id = Column(Integer, ForeignKey("sales.id"), index=True)
    #: Opcional: una línea puede no tener producto de catálogo (un producto común que se tecleó en la caja, o uno que ya
    #: se borró). Por eso la línea guarda su propio SNAPSHOT de código y nombre.
    product_id = Column(Integer, ForeignKey("products.id"), index=True, nullable=True)
    code = Column(String, nullable=False, default="")
    name = Column(String, nullable=False, default="")
    quantity = Column(Quantity, nullable=False)
    #: Precio por unidad YA con el descuento (lo que de verdad se cobró). Sin descuento es igual a `list_price`.
    unit_price = Column(Money, nullable=False)
    #: Precio de lista al vender, antes de cualquier descuento. Si no se indica, es el mismo `unit_price`.
    list_price = Column(Money, nullable=False, default=lambda ctx: ctx.get_current_parameters()["unit_price"])
    #: Descuento de TODA la línea (el propio más la parte que le tocó del descuento al carrito).
    discount_amount = Column(Money, nullable=False, default=0.0)
    #: Costo al momento de la venta. Sin esto, la utilidad histórica cambia
    #: cada vez que se actualiza el costo del producto.
    #: NULL = costo desconocido al vender: la línea cuenta como ingreso pero no entra en la utilidad conocida.
    unit_cost = Column(Money, nullable=True)
    subtotal = Column(Money, nullable=False)
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)

    sale = relationship("Sale", back_populates="items")
    product = relationship("Product", back_populates="sale_items")

    @property
    def display_name(self) -> str:
        """El nombre con el que se vendió. Es el snapshot; el producto actual puede haber cambiado de nombre o no existir."""
        if self.name:
            return self.name
        return self.product.name if self.product is not None else "(sin nombre)"

    @property
    def profit(self) -> float | None:
        """Utilidad de la línea, o `None` si no se conoce su costo."""
        if self.unit_cost is None:
            return None
        return sum_pesos(self.subtotal, -line_pesos(self.unit_cost, self.quantity))


@event.listens_for(Session, "do_orm_execute")
def _hide_cancelled_sales(state):
    """Toda consulta de ventas excluye las canceladas, salvo que pida lo contrario.

    Sin esto habría que acordarse de `Sale.status == 'cerrada'` en cada reporte, tablero, corte y resumen, y bastaría un
    olvido para que una venta cancelada siguiera sumando dinero. Quien necesite verlas (el historial, o calcular el
    siguiente folio) usa `execution_options(include_cancelled=True)`.
    """
    if state.is_select and not state.execution_options.get("include_cancelled", False):
        state.statement = state.statement.options(
            with_loader_criteria(Sale, Sale.status == SALE_CLOSED, include_aliases=True)
        )
