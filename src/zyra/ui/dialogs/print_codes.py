"""Imprimir códigos: hoja para la caja o etiquetas adhesivas.

Se abre desde Inventario. Tres decisiones, cada una con pocas opciones a la
vista (nada escondido en menús):

1. **Qué productos:** los que no traen código de barras (lo normal: son los
   que el cajero no puede escanear) o los que se ven en la lista filtrada.
2. **Qué imprimir:** la hoja de códigos para pegar junto a la caja, o
   etiquetas para cada pieza.
3. **Cómo:** guardar un PDF (se abre solo) o mandarlo directo a la impresora.

Abajo se dice cuánto va a salir ("12 productos · 36 etiquetas · 2 hojas")
antes de gastar papel.
"""

from __future__ import annotations

from pathlib import Path

from loguru import logger
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from zyra.config.settings import get_settings
from zyra.config.theme import SPACE, WARNING
from zyra.services import labels_service
from zyra.services.catalog_service import ProductRow
from zyra.services.labels_service import DEFAULT_LAYOUT, LAYOUTS, MAX_COPIES
from zyra.ui import printing
from zyra.ui.helpers import error, label
from zyra.ui.widgets import (
    Card,
    PrimaryButton,
    SecondaryButton,
    SegmentedControl,
    StyledCombo,
)

SOURCE_NO_BARCODE = "sin_codigo"
SOURCE_LIST = "lista"
KIND_SHEET = "hoja"
KIND_LABELS = "etiquetas"


class PrintCodesDialog(QDialog):
    def __init__(self, visible_products: list[ProductRow], parent=None):
        super().__init__(parent)
        self._visible = list(visible_products)
        self._no_barcode = labels_service.products_without_barcode()
        self.setWindowTitle("Imprimir códigos")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        # Márgenes y separación justos: con 24/12 px el diálogo de etiquetas medía
        # 606 px y no cabe en una laptop de 543 px.
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        layout.setSpacing(SPACE[2])

        layout.addWidget(label("Imprimir códigos", role="title"))
        intro = label(
            "Para los productos que no traen código de barras: una hoja para escanear desde la "
            "caja, o etiquetas para pegarles.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addSpacing(SPACE[2])

        layout.addWidget(label("¿QUÉ PRODUCTOS?", role="overline"))
        self.source = SegmentedControl(
            [
                (SOURCE_NO_BARCODE, f"Sin código de barras ({len(self._no_barcode)})"),
                (SOURCE_LIST, f"Los de la lista ({len(self._visible)})"),
            ],
            SOURCE_NO_BARCODE if self._no_barcode else SOURCE_LIST,
        )
        self.source.changed.connect(lambda _k: self._update())
        layout.addWidget(self.source)

        layout.addWidget(label("¿QUÉ IMPRIMIR?", role="overline"))
        self.kind = SegmentedControl([(KIND_SHEET, "Hoja para la caja"), (KIND_LABELS, "Etiquetas")], KIND_SHEET)
        self.kind.changed.connect(lambda _k: self._update())
        layout.addWidget(self.kind)

        self.label_options = QWidget()
        options = QVBoxLayout(self.label_options)
        options.setContentsMargins(0, SPACE[1], 0, 0)
        options.setSpacing(SPACE[2])
        self.cmb_layout = StyledCombo()
        for key, sheet in LAYOUTS.items():
            self.cmb_layout.addItem(sheet.name, key)
        self.cmb_layout.setCurrentIndex(self.cmb_layout.findData(DEFAULT_LAYOUT))
        self.cmb_layout.currentIndexChanged.connect(lambda _i: self._update())
        self.spn_copies = QSpinBox()
        self.spn_copies.setRange(1, MAX_COPIES)
        self.spn_copies.setSuffix(" por producto")
        self.spn_copies.valueChanged.connect(lambda _v: self._update())
        self.chk_price = QCheckBox("Poner el precio en la etiqueta")
        self.chk_price.setChecked(True)
        # Hoja y copias en una fila: son dos renglones de formulario de menos.
        pair = QHBoxLayout()
        pair.setSpacing(SPACE[3])
        pair.addWidget(label("Hoja:"))
        pair.addWidget(self.cmb_layout, 1)
        pair.addWidget(label("Copias:"))
        pair.addWidget(self.spn_copies)
        options.addLayout(pair)
        options.addWidget(self.chk_price)
        layout.addWidget(self.label_options)

        self.summary_card = Card(elevated=False)
        summary_layout = QVBoxLayout(self.summary_card)
        summary_layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        self.lbl_summary = label("", role="section")
        self.lbl_warning = label("", role="caption")
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.setStyleSheet(f"color:{WARNING};")
        summary_layout.addWidget(self.lbl_summary)
        summary_layout.addWidget(self.lbl_warning)
        layout.addSpacing(SPACE[2])
        layout.addWidget(self.summary_card)

        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        cancel = SecondaryButton("Cerrar")
        cancel.clicked.connect(self.reject)
        self.btn_print = SecondaryButton("Imprimir…", "imprimir")
        self.btn_print.clicked.connect(self._print)
        self.btn_pdf = PrimaryButton("Guardar PDF", "exportar")
        self.btn_pdf.setDefault(True)
        self.btn_pdf.clicked.connect(self._save_pdf)
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(self.btn_print)
        buttons.addWidget(self.btn_pdf)
        layout.addLayout(buttons)

        self._update()

    # ── Estado ───────────────────────────────────────────────────────────

    def _products(self) -> list[ProductRow]:
        return self._no_barcode if self.source.current() == SOURCE_NO_BARCODE else self._visible

    def _layout(self):
        return None if self.kind.current() == KIND_SHEET else LAYOUTS[self.cmb_layout.currentData()]

    def _items(self):
        copies = self.spn_copies.value() if self.kind.current() == KIND_LABELS else 1
        return labels_service.build_items(self._products(), copies)

    def _update(self) -> None:
        self.label_options.setVisible(self.kind.current() == KIND_LABELS)
        items = self._items()
        sheet = self._layout()

        if not items:
            self.lbl_summary.setText(
                "No hay productos sin código de barras."
                if self.source.current() == SOURCE_NO_BARCODE
                else "La lista está vacía."
            )
            self.lbl_warning.setText("")
        else:
            self.lbl_summary.setText(labels_service.summary(items, sheet))
            width = printing.code_sheet_barcode_width() if sheet is None else printing.label_barcode_width(sheet)
            if printing.smallest_module_mm(items, width) < printing.MIN_READABLE_MODULE_MM:
                self.lbl_warning.setText(
                    "Algunos códigos largos quedan muy angostos en esta hoja y el lector podría no "
                    "leerlos. Para esos, use la hoja carta de 30."
                )
            else:
                self.lbl_warning.setText("")
        self.lbl_warning.setVisible(bool(self.lbl_warning.text()))
        self.btn_pdf.setEnabled(bool(items))
        self.btn_print.setEnabled(bool(items))
        self.adjustSize()

    def _page_size(self) -> tuple[float, float]:
        sheet = self._layout()
        if sheet is None:
            return labels_service.LETTER_W, labels_service.LETTER_H
        return sheet.page_width, sheet.page_height

    def _render(self, device) -> int:
        items = self._items()
        sheet = self._layout()
        if sheet is None:
            return printing.render_code_sheet(device, items, get_settings().business_name)
        return printing.render_labels(device, items, sheet, self.chk_price.isChecked())

    # ── Acciones ─────────────────────────────────────────────────────────

    def _save_pdf(self) -> None:
        sugerido = "hoja_de_codigos.pdf" if self._layout() is None else "etiquetas.pdf"
        path, _f = QFileDialog.getSaveFileName(self, "Guardar PDF", sugerido, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            writer = printing.pdf_writer(path, *self._page_size())
            self._render(writer)
            del writer  # cierra el archivo antes de abrirlo
        except Exception as exc:
            logger.exception("Error generando el PDF de códigos")
            error(self, "No se pudo guardar", str(exc))
            return
        logger.info(f"PDF de códigos guardado: {Path(path).name}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.accept()

    def _print(self) -> None:
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.HighResolution)
        printing.prepare_printer(printer, *self._page_size())
        if QPrintDialog(printer, self).exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._render(printer)
        except Exception as exc:
            logger.exception("Error imprimiendo códigos")
            error(self, "No se pudo imprimir", str(exc))
            return
        self.accept()
