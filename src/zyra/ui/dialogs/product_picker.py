"""Varios productos llevan el mismo código: se elige cuál se vende.

Pasa cuando dos artículos de categorías distintas comparten código de barras. La caja no puede adivinar cuál es, así que
muestra las opciones con lo que las distingue: nombre, categoría, precio y existencia.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from zyra.config.theme import SPACE
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.ui.helpers import label
from zyra.ui.widgets import PrimaryButton, SecondaryButton


class ProductPickerDialog(QDialog):
    """Devuelve en `chosen` el producto elegido, o None si se canceló."""

    def __init__(self, code: str, products, parent=None):
        super().__init__(parent)
        self.chosen = None
        self.setWindowTitle("Elija el producto")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[3])
        layout.addWidget(label(f"El código {code} corresponde a {len(products)} productos", role="title"))
        hint = label("Elija el que se va a vender. Doble clic o Enter también sirven.", role="subtitle")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.list = QListWidget()
        self.list.setAccessibleName("Productos con este código")
        for product in products:
            categoria = product.category_name.title() if product.category_name else "Sin categoría"
            text = (f"{product.name}\n"
                    f"{categoria} · {fmt_money(product.sale_price)} · existencia {fmt_qty(product.stock)}")
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, product)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _item: self._accept_current())
        layout.addWidget(self.list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        choose = PrimaryButton("Vender este")
        choose.setDefault(True)
        choose.clicked.connect(self._accept_current)
        buttons.addWidget(cancel)
        buttons.addWidget(choose)
        layout.addLayout(buttons)

    def _accept_current(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self.chosen = item.data(Qt.UserRole)
        self.accept()
