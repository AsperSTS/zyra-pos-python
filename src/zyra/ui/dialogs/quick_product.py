"""Alta rápida de un producto en plena venta.

El caso: el cliente está en el mostrador con un comal que no tiene código de
barras y nunca se dio de alta. Hay que cobrarlo **ahora**, no después de llenar
un formulario de ocho campos.

Pide lo mínimo — nombre, precio, categoría — y le asigna un código interno de
4 dígitos solo. El resto se completa después desde Inventario.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QVBoxLayout

from zyra.config.theme import SPACE, SUCCESS
from zyra.core.formatting import fmt_money
from zyra.services import catalog_service
from zyra.services.catalog_service import CatalogError, ProductRow
from zyra.ui.dialogs.product import category_from
from zyra.ui.helpers import error, label, warn
from zyra.ui.widgets import (
    Card,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    SuggestingLineEdit,
    UpperCombo,
)


class QuickProductDialog(QDialog):
    def __init__(self, initial_name: str = "", parent=None):
        super().__init__(parent)
        self.created: ProductRow | None = None
        self.setWindowTitle("Producto común")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Producto común", role="title"))
        layout.addWidget(
            label(
                "Algo que llegó sin código de barras. La app le asigna un código "
                "de 4 dígitos; los demás datos los completas después.",
                role="subtitle",
            )
        )

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.inp_name = SuggestingLineEdit("EJ: COMAL DE BARRO")
        self.inp_name.setText(initial_name.upper())
        # Sugerir lo que ya existe evita capturar el mismo producto dos veces
        # con nombres ligeramente distintos.
        self.inp_name.textChanged.connect(self._update_suggestions)

        self.cmb_category = UpperCombo()
        self.cmb_category.addItem("SIN CATEGORÍA", None)
        for category_id, name in catalog_service.list_categories():
            self.cmb_category.addItem(name, category_id)

        self.inp_price = MoneyInput()
        self.inp_cost = MoneyInput()
        self.inp_quantity = MoneyInput(1.0)

        form.addRow("Producto *:", self.inp_name)
        form.addRow("Categoría:", self.cmb_category)
        form.addRow("Lo compraste en *:", self.inp_cost)
        form.addRow("Lo vendes en *:", self.inp_price)
        form.addRow("Cuántas unidades *:", self.inp_quantity)
        layout.addLayout(form)

        self.hint = Card(elevated=False)
        hint_layout = QVBoxLayout(self.hint)
        hint_layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        self.lbl_margin = label("", role="caption")
        hint_layout.addWidget(self.lbl_margin)
        layout.addWidget(self.hint)
        self.hint.setVisible(False)

        self.inp_price.textChanged.connect(self._update_margin)
        self.inp_cost.textChanged.connect(self._update_margin)

        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_save = PrimaryButton("Crear y agregar", "agregar")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        self.inp_name.setFocus()
        if initial_name:
            self.inp_cost.setFocus()

    # ── Ayudas en vivo ───────────────────────────────────────────────────

    def _update_suggestions(self, text: str) -> None:
        self.inp_name.set_suggestions(catalog_service.suggest_names(text))

    def _update_margin(self) -> None:
        price = self.inp_price.value()
        cost = self.inp_cost.value()
        if price <= 0 or cost <= 0:
            self.hint.setVisible(False)
            return
        margin = (price - cost) / price * 100
        profit = price - cost
        self.lbl_margin.setText(
            f"Ganas {fmt_money(profit)} por pieza · margen {margin:.0f}%"
        )
        self.lbl_margin.setStyleSheet(
            f"color:{SUCCESS};" if margin >= 20 else ""
        )
        self.hint.setVisible(True)

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save(self) -> None:
        name = self.inp_name.text().strip()
        price = self.inp_price.value()

        if not name:
            warn(self, "Falta el nombre", "Escribe cómo se llama el producto.")
            self.inp_name.setFocus()
            return
        if self.inp_cost.value() <= 0:
            warn(
                self,
                "Falta el costo",
                "Escribe en cuánto lo compraste.\n\nSin ese dato la app "
                "reportaría toda la venta como ganancia y tus números "
                "saldrían inflados.",
            )
            self.inp_cost.setFocus()
            return
        if price <= 0:
            warn(self, "Falta el precio", "Escribe en cuánto lo vas a vender.")
            self.inp_price.setFocus()
            return
        if self.inp_quantity.value(1.0) <= 0:
            warn(self, "Faltan las unidades", "¿Cuántas piezas tienes?")
            self.inp_quantity.setFocus()
            return

        try:
            self.created = catalog_service.quick_create(
                name=name,
                sale_price=price,
                category_id=category_from(self.cmb_category),
                cost_price=self.inp_cost.value(),
                stock=max(1.0, self.inp_quantity.value(1.0)),
            )
        except CatalogError as exc:
            warn(self, "No se pudo crear", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error en alta rápida")
            error(self, "Error", str(exc))
            return

        self.accept()
