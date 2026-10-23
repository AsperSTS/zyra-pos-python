"""Códigos de barras de un producto (el caso Hot Wheels).

Un mismo artículo para el negocio —mismo precio, mismo lugar, mismo montón de
stock— puede traer varios códigos de fábrica distintos. Aquí se le agregan:
se escanea el empaque nuevo y listo. Después, cualquiera de sus códigos lo
encuentra en la caja.
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from zyra.config.theme import SPACE
from zyra.services import catalog_service
from zyra.services.catalog_service import CatalogError, ProductRow
from zyra.ui.helpers import cell, centered, confirm, label, warn
from zyra.ui.widgets import (
    Badge,
    FormInput,
    IconButton,
    PrimaryButton,
    ScanLineEdit,
    SecondaryButton,
    StyledTable,
)


class BarcodesDialog(QDialog):
    def __init__(self, product: ProductRow, parent=None):
        super().__init__(parent)
        self.product = product
        self.changed = False
        self.setWindowTitle(f"Códigos — {product.name}")
        self.setMinimumWidth(620)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Códigos de barras", role="title"))
        intro = label(
            f"Todos estos códigos venden el mismo producto: {product.name}. "
            "Úsalo cuando el mismo artículo llega en empaques con códigos distintos.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = StyledTable(["CÓDIGO", "NOTA", "", ""], stretch_column=1)
        self.table.fix_column_width(2, 130)
        self.table.fix_column_width(3, 64)
        self.table.set_touch_mode(True)
        layout.addWidget(self.table)

        row = QHBoxLayout()
        row.setSpacing(SPACE[2])
        self.inp_code = ScanLineEdit("Escanee el código nuevo")
        self.inp_code.scanned.connect(lambda _c: self._add())
        self.inp_code.submitted.connect(lambda _c: self._add())
        self.inp_label = FormInput("Nota (opcional)")
        self.inp_label.setToolTip("Para distinguirlo, por ejemplo: SERIE 2025")
        self.inp_label.setFixedWidth(170)
        btn_add = PrimaryButton("Agregar", "agregar")
        btn_add.clicked.connect(self._add)
        row.addWidget(self.inp_code, 2)
        row.addWidget(self.inp_label, 1)
        row.addWidget(btn_add)
        layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close = SecondaryButton("Listo")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self._render()
        self.inp_code.setFocus()

    def _render(self) -> None:
        codes = catalog_service.list_barcodes(self.product.id)
        self.table.setRowCount(len(codes))
        for row, (code, note, is_main) in enumerate(codes):
            self.table.setItem(row, 0, cell(code, bold=is_main))
            self.table.setItem(row, 1, cell(note if not is_main else ""))
            if is_main:
                # "dark" no es un tono de insignia: salía sin fondo.
                self.table.setCellWidget(row, 2, centered(Badge("Principal", "lime"), align_left=True))
            else:
                button = IconButton("borrar", f"Quitar el código {code}", variant="danger-soft", size=32)
                button.clicked.connect(lambda _c=False, c=code: self._remove(c))
                self.table.setCellWidget(row, 3, centered(button))

    def _add(self) -> None:
        code = self.inp_code.text().strip()
        if not code:
            return
        try:
            catalog_service.add_barcode(self.product.id, code, self.inp_label.text())
        except CatalogError as exc:
            warn(self, "No se pudo agregar", str(exc))
            self.inp_code.selectAll()
            return
        self.changed = True
        self.inp_code.reset()
        self.inp_label.clear()
        self._render()

    def _remove(self, code: str) -> None:
        if not confirm(self, "Quitar código", f"¿Quitar el código {code} de {self.product.name}?"):
            return
        try:
            catalog_service.remove_barcode(self.product.id, code)
        except CatalogError as exc:
            warn(self, "No se pudo quitar", str(exc))
            return
        self.changed = True
        self._render()
