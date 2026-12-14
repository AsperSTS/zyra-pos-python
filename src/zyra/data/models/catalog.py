"""Catálogo: categorías, productos y sus códigos."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow
from zyra.data.types import Money, Quantity

#: Producto vendido por unidad entera (default) o por peso/medida.
UNIT_PIECE = "PIEZA"
UNIT_WEIGHT = "GRANEL"
UNITS = (UNIT_PIECE, UNIT_WEIGHT)

#: Origen del código principal de un producto.
CODE_BARCODE = "barras"  # traía código de fábrica
CODE_INTERNAL = "interno"  # se le asignó uno de 4 dígitos


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)
    #: Para ordenar en la UI: las categorías que más se venden, primero.
    sort_order = Column(Integer, default=100)
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)

    products = relationship("Product", back_populates="category")

    def __repr__(self) -> str:
        return f"<Category {self.name}>"


class ProductBarcode(Base):
    """Código de barras adicional de un producto.

    Resuelve el caso de los Hot Wheels: son el mismo artículo para el negocio
    (mismo precio, mismo lugar en el estante, mismo montón de stock) pero cada
    empaque trae un código distinto. Sin esto, el dueño tendría que dar de alta
    un producto por cada carrito y el reporte diría que vendió 40 productos
    distintos de 1 pieza cada uno, en vez de 40 Hot Wheels.

    Se escanea cualquiera de los códigos y se resuelve al mismo producto.
    """

    __tablename__ = "product_barcodes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("products.id"), index=True, nullable=False)
    #: No es único (desde la versión 3): dos productos distintos pueden llevar el mismo código; en la caja se elige cuál.
    barcode = Column(String, index=True, nullable=False)
    #: Nota opcional para distinguirlos ("SERIE 2024", "EMPAQUE AZUL").
    label = Column(String, default="")
    created_at = Column(DateTime, default=utcnow)

    product = relationship("Product", back_populates="extra_barcodes")

    def __repr__(self) -> str:
        return f"<ProductBarcode {self.barcode}>"


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)

    #: Código principal. Puede ser el de fábrica o uno interno de 4 dígitos. No es único: el mismo código puede
    #: existir en productos de categorías distintas, y en la caja se elige cuál se vende.
    barcode = Column(String, index=True, nullable=False)
    code_type = Column(String, default=CODE_BARCODE)
    #: Código corto de 4 dígitos para artículos sin código de fábrica (un
    #: comal, una escoba). Se teclea en la caja en vez de escanear.
    internal_code = Column(String, unique=True, index=True, nullable=True)

    name = Column(String, nullable=False, index=True)
    #: `name` sin acentos, para buscar. Se recalcula al guardar.
    search_name = Column(String, index=True, default="")
    description = Column(String, default="")

    #: NULL = costo desconocido. Jamás 0 para decir "no sé": produciría una utilidad falsa del 100 %.
    cost_price = Column(Money, nullable=True)
    sale_price = Column(Money, nullable=False)

    #: Precio que entra en vigor cuando se agote el stock viejo. Ver
    #: `zyra.services.stock_service`: permite subir el precio sólo a la
    #: mercancía nueva sin tocar la que ya estaba en el estante.
    next_sale_price = Column(Money, nullable=True)
    next_cost_price = Column(Money, nullable=True)
    #: Cuando `stock` baje a este número, `next_sale_price` toma el lugar de
    #: `sale_price`.
    next_price_at_stock = Column(Quantity, nullable=True)

    stock = Column(Quantity, default=0.0)
    stock_min = Column(Quantity, default=5.0)
    unit = Column(String, default=UNIT_PIECE)

    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True)
    active = Column(Boolean, default=True, index=True)
    created_at = Column(DateTime, default=utcnow)
    #: Quién lo dio de alta. En una alta rápida desde la caja, el cajero.
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    #: Clave del producto en el sistema de origen (Eleventa), para
    #: re-importar sin duplicar. Ver zyra.migration.eleventa.
    external_id = Column(String, index=True, nullable=True)

    category = relationship("Category", back_populates="products")
    sale_items = relationship("SaleItem", back_populates="product")
    extra_barcodes = relationship(
        "ProductBarcode", back_populates="product", cascade="all, delete-orphan"
    )
    stock_entries = relationship(
        "StockEntry", back_populates="product", cascade="all, delete-orphan"
    )

    @property
    def margin_pct(self) -> float | None:
        """Margen sobre el precio; `None` si no se conoce el costo."""
        if self.cost_price is None:
            return None
        if not self.sale_price:
            return 0.0
        return (self.sale_price - self.cost_price) / self.sale_price * 100

    @property
    def is_low_stock(self) -> bool:
        return (self.stock or 0) <= (self.stock_min or 0)

    @property
    def has_pending_price(self) -> bool:
        return self.next_sale_price is not None

    @property
    def display_code(self) -> str:
        """Lo que se le enseña al usuario: el interno si tiene, si no el de barras."""
        return self.internal_code or self.barcode

    @property
    def all_barcodes(self) -> list[str]:
        return [self.barcode] + [b.barcode for b in self.extra_barcodes]

    def __repr__(self) -> str:
        return f"<Product {self.display_code} {self.name}>"
