"""Ventas y sus renglones."""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow

PAYMENT_CASH = "efectivo"
PAYMENT_CARD = "tarjeta"
PAYMENT_TRANSFER = "transferencia"
PAYMENT_CREDIT = "fiado"

PAYMENT_METHODS = (PAYMENT_CASH, PAYMENT_CARD, PAYMENT_TRANSFER, PAYMENT_CREDIT)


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
    total = Column(Float, nullable=False)
    payment = Column(Float, default=0.0)
    change = Column(Float, default=0.0)
    payment_method = Column(String, default=PAYMENT_CASH)
    notes = Column(String, default="")
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)
    #: Quién cobró. Necesario para el corte de caja por cajero y para saber a
    #: quién preguntarle si una venta sale rara.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    #: En qué caja/carrito se hizo (1-4). Útil si después hay varias terminales.
    register = Column(Integer, default=1)
    external_id = Column(String, index=True, nullable=True)

    items = relationship(
        "SaleItem", back_populates="sale", cascade="all, delete-orphan"
    )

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
    product_id = Column(Integer, ForeignKey("products.id"), index=True)
    quantity = Column(Float, nullable=False)
    unit_price = Column(Float, nullable=False)
    #: Costo al momento de la venta. Sin esto, la utilidad histórica cambia
    #: cada vez que se actualiza el costo del producto.
    unit_cost = Column(Float, default=0.0)
    subtotal = Column(Float, nullable=False)

    sale = relationship("Sale", back_populates="items")
    product = relationship("Product", back_populates="sale_items")

    @property
    def profit(self) -> float:
        return (self.unit_price - self.unit_cost) * self.quantity
