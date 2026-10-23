"""Dibujo de etiquetas y hoja de códigos, a PDF o directo a la impresora.

Todo se dibuja con `QPainter` sobre un `QPagedPaintDevice`, así que el mismo
código sirve para `QPdfWriter` (guardar PDF) y para `QPrinter` (imprimir). Las
medidas llegan en milímetros desde `labels_service` y se convierten a puntos
del dispositivo con su resolución real: en una impresora de 203 dpi y en un PDF
de 600 dpi la etiqueta mide lo mismo.

**Las barras se dibujan como rectángulos de ancho exacto**, no como imagen: una
imagen escalada suaviza los bordes y el lector falla con barras borrosas.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QPageLayout,
    QPageSize,
    QPainter,
    QPdfWriter,
    QPen,
)

from zyra.config.theme import FONT_FAMILY
from zyra.core.code128 import QUIET_ZONE, modules, total_modules
from zyra.core.formatting import fmt_date_long, fmt_money
from zyra.services.labels_service import (
    CODE_SHEET_ROWS_PER_PAGE,
    LETTER_H,
    LETTER_W,
    LabelItem,
    LabelLayout,
    paginate,
)

PDF_DPI = 600
#: Módulo más ancho que se permite. Más ancho no lee mejor y desperdicia hoja.
MAX_MODULE_MM = 0.40
#: Debajo de esto muchos lectores de caja ya no leen bien. Se avisa al usuario.
MIN_READABLE_MODULE_MM = 0.19

INK = QColor("#000000")
MUTED = QColor("#555555")
RULE = QColor("#CCCCCC")


class _Canvas:
    """Ayudante para dibujar en milímetros sobre cualquier dispositivo."""

    def __init__(self, painter: QPainter):
        self.painter = painter
        self.dpi = painter.device().logicalDpiX()

    def px(self, mm: float) -> float:
        return mm * self.dpi / 25.4

    def rect(self, x: float, y: float, w: float, h: float) -> QRectF:
        return QRectF(self.px(x), self.px(y), self.px(w), self.px(h))

    def font(self, points: float, bold: bool = False, mono: bool = False) -> QFont:
        font = QFont(FONT_FAMILY)
        if mono:
            # La primera que exista: Consolas en Windows, Menlo en Mac.
            font.setFamilies(["Consolas", "Menlo", "DejaVu Sans Mono", "Courier New"])
            font.setStyleHint(QFont.Monospace)
        font.setPointSizeF(points)
        font.setBold(bold)
        return font

    def text(self, rect: QRectF, text: str, points: float, bold: bool = False,
             align=Qt.AlignLeft | Qt.AlignVCenter, color: QColor = INK, mono: bool = False) -> None:
        font = self.font(points, bold, mono)
        self.painter.setFont(font)
        self.painter.setPen(color)
        elided = QFontMetricsF(font, self.painter.device()).elidedText(text, Qt.ElideRight, rect.width())
        self.painter.drawText(rect, int(align), elided)

    def barcode(self, x: float, y: float, w: float, h: float, code: str) -> float:
        """Dibuja el código centrado en el rectángulo. Devuelve el módulo en mm."""
        total = total_modules(code)
        module = min(w / total, MAX_MODULE_MM)
        start = x + (w - module * total) / 2 + QUIET_ZONE * module
        self.painter.setPen(Qt.NoPen)
        self.painter.setBrush(INK)
        cursor = start
        bar = True
        for width in modules(code):
            if bar:
                self.painter.drawRect(self.rect(cursor, y, width * module, h))
            cursor += width * module
            bar = not bar
        self.painter.setBrush(Qt.NoBrush)
        return module


def smallest_module_mm(items: list[LabelItem], width_mm: float) -> float:
    """El módulo más angosto que saldría: para avisar si no se va a poder leer."""
    if not items:
        return MAX_MODULE_MM
    return min(min(width_mm / total_modules(item.code), MAX_MODULE_MM) for item in items)


def label_barcode_width(layout: LabelLayout) -> float:
    return layout.label_width - 2 * _padding(layout)


def code_sheet_barcode_width() -> float:
    return 62.0


def _padding(layout: LabelLayout) -> float:
    return 1.5 if layout.label_height < 24 else 2.5


# ── Dispositivos ─────────────────────────────────────────────────────────


def pdf_writer(path: str | Path, width_mm: float, height_mm: float) -> QPdfWriter:
    writer = QPdfWriter(str(path))
    writer.setResolution(PDF_DPI)
    writer.setCreator("Zyra")
    writer.setPageLayout(
        QPageLayout(
            QPageSize(QSizeF(width_mm, height_mm), QPageSize.Millimeter, "", QPageSize.ExactMatch),
            QPageLayout.Portrait,
            QMarginsF(0, 0, 0, 0),
            QPageLayout.Millimeter,
        )
    )
    return writer


def prepare_printer(printer, width_mm: float, height_mm: float) -> None:
    """Deja un `QPrinter` con la hoja y sin márgenes: las medidas son absolutas."""
    printer.setPageLayout(
        QPageLayout(
            QPageSize(QSizeF(width_mm, height_mm), QPageSize.Millimeter, "", QPageSize.FuzzyMatch),
            QPageLayout.Portrait,
            QMarginsF(0, 0, 0, 0),
            QPageLayout.Millimeter,
        )
    )
    printer.setFullPage(True)


# ── Etiquetas ────────────────────────────────────────────────────────────


def render_labels(device, items: list[LabelItem], layout: LabelLayout, show_price: bool = True) -> int:
    """Dibuja las etiquetas página por página. Devuelve cuántas páginas usó."""
    pages = paginate(items, layout.per_page)
    painter = QPainter(device)
    try:
        canvas = _Canvas(painter)
        for number, page in enumerate(pages):
            if number:
                device.newPage()
            for index, item in enumerate(page):
                x, y = layout.position(index)
                _draw_label(canvas, x, y, layout, item, show_price)
    finally:
        painter.end()
    return len(pages)


def _draw_label(canvas: _Canvas, x: float, y: float, layout: LabelLayout, item: LabelItem, show_price: bool) -> None:
    pad = _padding(layout)
    small = layout.label_height < 24
    inner_w = layout.label_width - 2 * pad
    name_h = 3.2 if small else 4.2
    footer_h = 3.0 if small else 4.0
    bar_h = layout.label_height - 2 * pad - name_h - footer_h - 0.6

    canvas.text(canvas.rect(x + pad, y + pad, inner_w, name_h), item.name, 6 if small else 8, bold=True)
    canvas.barcode(x + pad, y + pad + name_h + 0.3, inner_w, bar_h, item.code)

    footer_y = y + layout.label_height - pad - footer_h
    code_w = inner_w * (0.55 if show_price else 1.0)
    canvas.text(canvas.rect(x + pad, footer_y, code_w, footer_h), item.code, 6 if small else 7.5, mono=True,
                align=(Qt.AlignLeft if show_price else Qt.AlignHCenter) | Qt.AlignVCenter)
    if show_price:
        canvas.text(canvas.rect(x + pad + code_w, footer_y, inner_w - code_w, footer_h), fmt_money(item.price),
                    7 if small else 9, bold=True, align=Qt.AlignRight | Qt.AlignVCenter)


def save_labels_pdf(path: str | Path, items: list[LabelItem], layout: LabelLayout, show_price: bool = True) -> int:
    writer = pdf_writer(path, layout.page_width, layout.page_height)
    writer.setTitle(f"Etiquetas — {layout.name}")
    return render_labels(writer, items, layout, show_price)


# ── Hoja de códigos para la caja ─────────────────────────────────────────

SHEET_MARGIN = 14.0
SHEET_HEADER = 24.0
SHEET_FOOTER = 10.0


def render_code_sheet(device, items: list[LabelItem], business_name: str) -> int:
    """Lista escaneable: nombre y precio a la izquierda, código a la derecha."""
    unique = list(dict.fromkeys(items))  # sin copias: es una lista, no etiquetas
    pages = paginate(unique, CODE_SHEET_ROWS_PER_PAGE)
    row_h = (LETTER_H - 2 * SHEET_MARGIN - SHEET_HEADER - SHEET_FOOTER) / CODE_SHEET_ROWS_PER_PAGE
    width = LETTER_W - 2 * SHEET_MARGIN
    bar_w = code_sheet_barcode_width()
    fecha = fmt_date_long(_dt.date.today())

    painter = QPainter(device)
    try:
        canvas = _Canvas(painter)
        for number, page in enumerate(pages):
            if number:
                device.newPage()
            left, top = SHEET_MARGIN, SHEET_MARGIN
            canvas.text(canvas.rect(left, top, width * 0.65, 8), business_name, 15, bold=True)
            canvas.text(canvas.rect(left + width * 0.65, top, width * 0.35, 8), "Hoja de códigos", 11,
                        bold=True, align=Qt.AlignRight | Qt.AlignVCenter)
            canvas.text(canvas.rect(left, top + 9, width, 6),
                        "Escanee desde aquí los productos que no traen código de barras.", 9, color=MUTED)
            canvas.text(canvas.rect(left, top + 15, width, 5), f"Actualizada el {fecha}", 8, color=MUTED)

            painter.setPen(QPen(RULE, canvas.px(0.25)))
            y = top + SHEET_HEADER
            for item in page:
                painter.drawLine(canvas.rect(left, y, width, 0).topLeft(), canvas.rect(left, y, width, 0).topRight())
                text_w = width - bar_w - 6
                canvas.text(canvas.rect(left, y + 2, text_w, 6), item.name, 11, bold=True)
                canvas.text(canvas.rect(left, y + 8.5, text_w * 0.5, 5.5), fmt_money(item.price), 11)
                canvas.text(canvas.rect(left + text_w * 0.5, y + 8.5, text_w * 0.5, 5.5), f"Código {item.code}", 9,
                            color=MUTED, mono=True)
                bar_x = left + width - bar_w
                canvas.barcode(bar_x, y + 2, bar_w, row_h - 8, item.code)
                canvas.text(canvas.rect(bar_x, y + row_h - 5.5, bar_w, 4), item.code, 8, mono=True,
                            align=Qt.AlignHCenter | Qt.AlignVCenter)
                painter.setPen(QPen(RULE, canvas.px(0.25)))
                y += row_h
            painter.drawLine(canvas.rect(left, y, width, 0).topLeft(), canvas.rect(left, y, width, 0).topRight())

            canvas.text(canvas.rect(left, LETTER_H - SHEET_MARGIN - 5, width, 5),
                        f"Página {number + 1} de {len(pages)}", 8, color=MUTED, align=Qt.AlignRight | Qt.AlignVCenter)
    finally:
        painter.end()
    return len(pages)


def save_code_sheet_pdf(path: str | Path, items: list[LabelItem], business_name: str) -> int:
    writer = pdf_writer(path, LETTER_W, LETTER_H)
    writer.setTitle(f"Hoja de códigos — {business_name}")
    return render_code_sheet(writer, items, business_name)
