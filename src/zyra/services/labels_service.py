"""Qué se imprime y cómo se reparte en la hoja: etiquetas y hoja de códigos.

Dos formatos, para dos problemas distintos:

- **Hoja de códigos para la caja.** Una lista con nombre, precio y código de
  barras de los productos **sin código de fábrica** (el comal, la escoba). Se
  pega junto a la caja y el cajero escanea desde la hoja en vez de buscar por
  nombre. Es lo que se hace en Eleventa con la "lista de artículos".
- **Etiquetas adhesivas.** Una por pieza (o las copias que se pidan) para
  pegarle al producto. Formatos de hoja comunes en papelerías de México y un
  rollo térmico.

Aquí sólo se decide *qué* va y *en qué página y lugar*: medidas en milímetros,
sin Qt. El dibujo vive en `ui/printing.py`.
"""

from __future__ import annotations

from dataclasses import dataclass

from zyra.core.code128 import BarcodeError, encode
from zyra.data.models.catalog import CODE_INTERNAL
from zyra.services import auth_service, catalog_service
from zyra.services.catalog_service import ProductRow

#: Más copias por producto de las que alguien pide a propósito.
MAX_COPIES = 200


@dataclass(frozen=True)
class LabelLayout:
    """Una hoja de etiquetas. Todas las medidas en milímetros."""

    key: str
    name: str
    page_width: float
    page_height: float
    columns: int
    rows: int
    label_width: float
    label_height: float
    margin_left: float
    margin_top: float
    gap_x: float = 0.0
    gap_y: float = 0.0

    @property
    def per_page(self) -> int:
        return self.columns * self.rows

    def position(self, index: int) -> tuple[float, float]:
        """Esquina superior izquierda (mm) de la etiqueta `index` de la página."""
        column = index % self.columns
        row = index // self.columns
        x = self.margin_left + column * (self.label_width + self.gap_x)
        y = self.margin_top + row * (self.label_height + self.gap_y)
        return x, y

    def fits(self) -> bool:
        """Que la última etiqueta no se salga de la hoja."""
        right = self.margin_left + self.columns * self.label_width + (self.columns - 1) * self.gap_x
        bottom = self.margin_top + self.rows * self.label_height + (self.rows - 1) * self.gap_y
        return right <= self.page_width + 0.01 and bottom <= self.page_height + 0.01


LETTER_W, LETTER_H = 215.9, 279.4
A4_W, A4_H = 210.0, 297.0

LAYOUTS: dict[str, LabelLayout] = {
    layout.key: layout
    for layout in (
        # Avery 5160 / equivalentes: la hoja de etiquetas más vendida en carta.
        LabelLayout("carta30", "Carta · 30 por hoja (6.7 × 2.5 cm)", LETTER_W, LETTER_H,
                    3, 10, 66.7, 25.4, 4.8, 12.7, gap_x=3.2),
        # Hoja A4 de 65 etiquetas chicas: rinde para códigos internos.
        LabelLayout("a4_65", "A4 · 65 por hoja (3.8 × 2.1 cm)", A4_W, A4_H,
                    5, 13, 38.1, 21.2, 4.7, 10.7, gap_x=2.5),
        # Impresora térmica de etiquetas: una por "página".
        LabelLayout("rollo50x25", "Rollo térmico · 5 × 2.5 cm", 50.0, 25.0,
                    1, 1, 50.0, 25.0, 0.0, 0.0),
    )
}
DEFAULT_LAYOUT = "carta30"

#: Hoja de códigos: renglones por página carta.
CODE_SHEET_ROWS_PER_PAGE = 12


@dataclass(frozen=True)
class LabelItem:
    code: str
    name: str
    price: float


def _item(product: ProductRow) -> LabelItem:
    return LabelItem(code=product.display_code, name=product.name, price=product.sale_price)


def products_without_barcode() -> list[ProductRow]:
    """Los que tienen código interno: los que más necesitan etiqueta."""
    return [p for p in catalog_service.list_products() if p.code_type == CODE_INTERNAL]


def build_items(products: list[ProductRow], copies: int = 1) -> list[LabelItem]:
    """Una entrada por etiqueta, en orden, con sus copias seguidas.

    Exige `imprimir_codigos`. Los productos cuyo código no se puede dibujar se
    saltan (no deberían existir: los códigos se normalizan al guardar).
    """
    auth_service.require("imprimir_codigos")
    copies = max(1, min(int(copies), MAX_COPIES))
    items: list[LabelItem] = []
    for product in products:
        try:
            encode(product.display_code)
        except BarcodeError:
            continue
        items.extend([_item(product)] * copies)
    return items


def paginate(items: list, per_page: int) -> list[list]:
    """Parte la lista en páginas de `per_page`."""
    if per_page <= 0:
        raise ValueError("per_page debe ser positivo")
    return [items[i : i + per_page] for i in range(0, len(items), per_page)]


def summary(items: list[LabelItem], layout: LabelLayout | None) -> str:
    """`12 productos · 36 etiquetas · 2 hojas`, para el diálogo.

    `layout=None` es la hoja de códigos para la caja.
    """

    def plural(count: int, word: str) -> str:
        return f"{count} {word}{'' if count == 1 else 's'}"

    per_page = CODE_SHEET_ROWS_PER_PAGE if layout is None else layout.per_page
    pages = len(paginate(items, per_page))
    parts = [plural(len({item.code for item in items}), "producto")]
    if layout is not None:
        parts.append(plural(len(items), "etiqueta"))
    # En rollo cada etiqueta es su propia "página": decir hojas confundiría.
    if layout is None or layout.per_page > 1:
        parts.append(plural(pages, "hoja"))
    return " · ".join(parts)
