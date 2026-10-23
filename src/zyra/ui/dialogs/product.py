"""Alta y edición de productos desde Inventario.

## Lo que se corrigió

- **Un error cerraba el formulario y se perdía lo capturado.** El diálogo
  aceptaba y la vista validaba después: si el código estaba repetido, había
  que volver a escribir los ocho campos. Ahora el diálogo guarda él mismo y,
  si algo falla, se queda abierto con el foco en el campo del problema.
- **No se podía dar de alta algo sin código de barras** desde aquí, aunque el
  servicio sí sabía asignarle uno interno. Ahora hay una casilla.
- **La existencia se sobreescribía al editar**, sin dejar rastro. Al editar ya
  sólo se muestra; se cambia con *Entrada de mercancía* (que sí queda en el
  historial).
- **Una categoría escrita a mano se perdía.** El combo dejaba escribirla pero
  se guardaba "sin categoría". Ahora se crea.
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.services import catalog_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.catalog_service import CatalogError, ProductRow
from zyra.ui.helpers import error, label, warn
from zyra.ui.widgets import (
    Card,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    UpperCombo,
    UpperLineEdit,
)

NO_CATEGORY = "SIN CATEGORÍA"


def category_from(combo: UpperCombo) -> int | None:
    """El id de la categoría elegida; si se escribió una nueva, la crea."""
    text = combo.currentText().strip()
    if not text or text == NO_CATEGORY:
        return None
    index = combo.findText(text, Qt.MatchFixedString)
    if index >= 0 and combo.itemData(index) is not None:
        return combo.itemData(index)
    return catalog_service.get_or_create_category(text)


class ProductDialog(QDialog):
    def __init__(self, product: ProductRow | None = None, parent=None):
        super().__init__(parent)
        self.product = product
        self.saved_id: int | None = None
        editing = product is not None
        self.setWindowTitle("Editar producto" if editing else "Nuevo producto")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        # Mismo ajuste que producto común: a 543 px de alto el diálogo debe caber.
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        layout.setSpacing(SPACE[3])

        heading = label(product.name if editing else "Nuevo producto", role="title")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        subtitle = label(
            f"Código {product.display_code} · {product.category_name or 'sin categoría'}"
            if editing
            else "Escanee su código o marque que no tiene. Todo se guarda en MAYÚSCULAS.",
            role="subtitle",
        )
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        prices = QFormLayout()
        prices.setSpacing(SPACE[3])
        prices.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        # ── Código ──
        self.inp_barcode = UpperLineEdit("Escanéelo aquí")
        self.chk_no_barcode = QCheckBox("No tiene código: asígnale uno de 4 dígitos")
        self.chk_no_barcode.toggled.connect(self._on_no_barcode)
        code_box = QVBoxLayout()
        code_box.setSpacing(SPACE[1])
        code_box.addWidget(self.inp_barcode)
        if not editing:
            code_box.addWidget(self.chk_no_barcode)
        form.addRow("Código *:", code_box)

        # ── Datos ──
        self.inp_name = UpperLineEdit("EJ: COCA COLA 600ML")
        self.inp_desc = UpperLineEdit("Opcional: sabor, tamaño, color…")
        self.cmb_category = UpperCombo()
        self.cmb_category.addItem(NO_CATEGORY, None)
        for category_id, name in catalog_service.list_categories():
            self.cmb_category.addItem(name, category_id)
        self.cmb_category.setToolTip("Elija una, o escriba el nombre de una nueva")
        form.addRow("Nombre *:", self.inp_name)
        form.addRow("Descripción:", self.inp_desc)
        form.addRow("Categoría:", self.cmb_category)

        # ── Precios ──
        self.inp_cost = MoneyInput()
        self.inp_price = MoneyInput()
        self.inp_cost.textChanged.connect(self._update_margin)
        self.inp_price.textChanged.connect(self._update_margin)
        prices.addRow("Costo:", self.inp_cost)
        prices.addRow("Precio de venta *:", self.inp_price)

        # ── Existencia ──
        self.inp_stock = MoneyInput(placeholder="0")
        self.inp_min = MoneyInput(placeholder="5")
        if editing:
            existencia = label(
                f"{fmt_qty(product.stock)} en existencia. Para modificarla use "
                "«Entrada de mercancía» (queda registrada).",
                role="caption",
            )
            existencia.setWordWrap(True)
            prices.addRow("Existencia:", existencia)
        else:
            prices.addRow("Existencia actual:", self.inp_stock)
        prices.addRow("Existencia mínima:", self.inp_min)

        self.tabs = QTabWidget()
        details_page = QWidget()
        details_layout = QVBoxLayout(details_page)
        details_layout.addLayout(form)
        details_layout.addStretch()
        self.tabs.addTab(details_page, "Producto")
        prices_page = QWidget()
        prices_layout = QVBoxLayout(prices_page)
        prices_layout.addLayout(prices)
        self.tabs.addTab(prices_page, "Precio y existencia")
        layout.addWidget(self.tabs)

        self.hint = Card(elevated=False)
        hint_layout = QVBoxLayout(self.hint)
        hint_layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        self.lbl_margin = label("", role="caption")
        self.lbl_margin.setWordWrap(True)
        hint_layout.addWidget(self.lbl_margin)
        self.hint.setVisible(False)
        prices_layout.addWidget(self.hint)
        prices_layout.addStretch()

        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_save = PrimaryButton("Guardar cambios" if editing else "Dar de alta", "guardar")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        if editing:
            self._fill_from(product)
            self.inp_name.setFocus()
        else:
            self.inp_barcode.setFocus()

    def _fill_from(self, product: ProductRow) -> None:
        self.inp_barcode.setText(product.barcode)
        self.inp_name.setText(product.name)
        self.inp_desc.setText(product.description)
        if product.cost_known:  # un costo desconocido se deja vacío, no como 0.00
            self.inp_cost.setText(f"{product.cost_price:.2f}")
        self.inp_price.setText(f"{product.sale_price:.2f}")
        self.inp_min.setText(f"{product.stock_min:g}")
        if product.category_id:
            index = self.cmb_category.findData(product.category_id)
            if index >= 0:
                self.cmb_category.setCurrentIndex(index)

    # ── Ayudas en vivo ───────────────────────────────────────────────────

    def _on_no_barcode(self, checked: bool) -> None:
        self.inp_barcode.setEnabled(not checked)
        if checked:
            self.inp_barcode.clear()
            self.inp_barcode.setPlaceholderText("Se asigna al guardar")
            self.inp_name.setFocus()
        else:
            self.inp_barcode.setPlaceholderText("Escanéelo aquí")
            self.inp_barcode.setFocus()

    def _update_margin(self) -> None:
        price = self.inp_price.value()
        cost = self.inp_cost.value()
        if price <= 0 or cost <= 0:
            self.hint.setVisible(False)
            return
        profit = price - cost
        if profit < 0:
            self.lbl_margin.setText(f"Pérdida de {fmt_money(-profit)} por pieza: el costo es mayor que el precio de venta.")
            self.lbl_margin.setStyleSheet(f"color:{DANGER};")
        else:
            margin = profit / price * 100
            self.lbl_margin.setText(f"Utilidad de {fmt_money(profit)} por pieza · margen {margin:.0f}%")
            self.lbl_margin.setStyleSheet(f"color:{SUCCESS};" if margin >= 20 else "")
        self.hint.setVisible(True)

    # ── Guardar ──────────────────────────────────────────────────────────

    def get_data(self) -> dict:
        return {
            "barcode": self.inp_barcode.text().strip(),
            "name": self.inp_name.text().strip(),
            "description": self.inp_desc.text().strip(),
            "cost_price": self.inp_cost.value() if self.inp_cost.value() > 0 else None,  # vacío = desconocido
            "sale_price": self.inp_price.value(),
            "stock": self.inp_stock.value(),
            "stock_min": self.inp_min.value(5.0),
        }

    def _save(self) -> None:
        data = self.get_data()
        sin_codigo = self.chk_no_barcode.isChecked()

        if not data["barcode"] and not sin_codigo:
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta el código", "Escanee el código, o marque que no tiene para asignarle uno.")
            self.inp_barcode.setFocus()
            return
        if not data["name"]:
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta el nombre", "Escriba el nombre del producto.")
            self.inp_name.setFocus()
            return
        if data["sale_price"] <= 0:
            self.tabs.setCurrentIndex(1)
            warn(self, "Falta el precio", "Escriba el precio de venta.")
            self.inp_price.setFocus()
            return

        try:
            data["category_id"] = category_from(self.cmb_category)
            if self.product is None:
                self.saved_id = catalog_service.create_product(data, assign_internal_code=sin_codigo)
            else:
                catalog_service.update_product(self.product.id, data)
                self.saved_id = self.product.id
        except (CatalogError, PermissionDenied) as exc:
            # El diálogo se queda abierto: lo capturado no se pierde.
            warn(self, "No se pudo guardar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error guardando producto")
            error(self, "Error", str(exc))
            return
        self.accept()
