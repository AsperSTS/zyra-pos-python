"""Alta rápida de un producto en plena venta.

El caso: el cliente está en el mostrador con un comal que no tiene código de
barras y nunca se dio de alta. Hay que cobrarlo **ahora**, no después de llenar
un formulario de ocho campos.

Pide nombre, categoría, costo, precio y unidades; así la utilidad y la
existencia quedan correctas desde la primera venta. Sin código escaneado,
asigna uno interno de 4 dígitos.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QVBoxLayout

from zyra.config.theme import DANGER, SPACE, SUCCESS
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
    def __init__(self, initial_name: str = "", barcode: str = "", parent=None):
        super().__init__(parent)
        self.created: ProductRow | None = None
        self.barcode = (barcode or "").strip()
        self.setWindowTitle("Producto común")
        # 480, no 440: la ayuda de la etiqueta ocupaba tres renglones con letra ancha.
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        # Un poco más justo que el resto: con 24/16 px el diálogo de producto común
        # pedía 552 px cuando aparece el aviso de margen.
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[3])

        layout.addWidget(label("Producto común", role="title"))
        subtitle = label(
            f"Se guarda con el código escaneado: {self.barcode}. En el siguiente escaneo el sistema lo reconocerá."
            if self.barcode
            else "Artículo sin código de barras. Se le asigna un código interno de 4 dígitos; "
            "los demás datos pueden completarse después.",
            role="subtitle",
        )
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        form = QFormLayout()
        form.setSpacing(SPACE[2])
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
        self.inp_cost = MoneyInput(placeholder="Opcional")
        self._cost_touched = False  # si la persona ya escribió el costo, no se le sobreescribe con la sugerencia
        self._price_touched = False
        self.inp_cost.textEdited.connect(lambda _t: setattr(self, "_cost_touched", True))
        self.inp_price.textEdited.connect(lambda _t: setattr(self, "_price_touched", True))
        self._history_note = ""
        self.inp_quantity = MoneyInput(1.0)

        form.addRow("Producto *:", self.inp_name)
        form.addRow("Categoría:", self.cmb_category)
        form.addRow("Costo:", self.inp_cost)
        form.addRow("Precio de venta *:", self.inp_price)
        form.addRow("Cantidad *:", self.inp_quantity)
        layout.addLayout(form)

        self.hint = Card(elevated=False)
        hint_layout = QVBoxLayout(self.hint)
        hint_layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        self.lbl_margin = label("", role="caption")
        self.lbl_margin.setWordWrap(True)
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
            self._update_suggestions(initial_name.upper())  # lo que ya se sabe de ese nombre
            self.inp_cost.setFocus()

    # ── Ayudas en vivo ───────────────────────────────────────────────────

    def _update_suggestions(self, text: str) -> None:
        self.inp_name.set_suggestions(catalog_service.suggest_names(text))
        # Si es algo que ya se compró o vendió, se sugiere el último costo: Enter lo confirma, escribir lo reemplaza.
        history = catalog_service.sale_history(text)
        # Lo aprendido de las ventas anteriores: último precio y costo, y cuántas veces se ha vendido sin registrar.
        if not self._price_touched and history is not None:
            self.inp_price.setText(f"{history.last_price:.2f}")
        if not self._cost_touched:
            last = catalog_service.last_known_cost(text)
            self.inp_cost.setText(f"{last:.2f}" if last else "")
        self._history_note = ""
        if history is not None and history.unregistered:
            self._history_note = (
                f"Ya vendiste {history.unregistered} de estos sin registrar"
                + ("; ya es hora de tenerlo como producto." if history.unregistered >= catalog_service.PROMOTE_AFTER else ".")
                + " Al crearlo se junta con ese historial."
            )
        self._update_margin()

    def _update_margin(self) -> None:
        price = self.inp_price.value()
        cost = self.inp_cost.value()
        if self._history_note:
            self._show_margin_with_note(price, cost)
            return
        self._margin_text(price, cost)

    def _show_margin_with_note(self, price: float, cost: float) -> None:
        self._margin_text(price, cost)
        base = self.lbl_margin.text()
        self.lbl_margin.setText(f"{self._history_note}\n{base}" if base and not self.hint.isHidden() else self._history_note)
        self.hint.setVisible(True)

    def _margin_text(self, price: float, cost: float) -> None:
        if price > 0 and cost <= 0:
            self.lbl_margin.setText("Sin costo capturado: la utilidad de este artículo se registrará como desconocida.")
            self.lbl_margin.setStyleSheet("")
            self.hint.setVisible(True)
            return
        if price <= 0 or cost <= 0:
            self.hint.setVisible(False)
            return
        margin = (price - cost) / price * 100
        profit = price - cost
        if profit < 0:
            # Antes decía "Ganas -$10.00": se leía como ganancia.
            self.lbl_margin.setText(
                f"Pérdida de {fmt_money(-profit)} por pieza: el costo es mayor que el precio de venta."
            )
            self.lbl_margin.setStyleSheet(f"color:{DANGER};")
        else:
            self.lbl_margin.setText(f"Utilidad de {fmt_money(profit)} por pieza · margen {margin:.0f}%")
            self.lbl_margin.setStyleSheet(f"color:{SUCCESS};" if margin >= 20 else "")
        self.hint.setVisible(True)

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save(self) -> None:
        name = self.inp_name.text().strip()
        price = self.inp_price.value()
        quantity = self.inp_quantity.value()

        if not name:
            warn(self, "Falta el nombre", "Escriba el nombre del producto.")
            self.inp_name.setFocus()
            return
        if price <= 0:
            warn(self, "Falta el precio", "Escriba el precio de venta.")
            self.inp_price.setFocus()
            return
        if quantity <= 0:
            warn(self, "Falta la cantidad", "Escriba la cantidad de piezas.")
            self.inp_quantity.setFocus()
            return

        try:
            self.created = catalog_service.quick_create(
                name=name,
                sale_price=price,
                category_id=category_from(self.cmb_category),
                cost_price=self.inp_cost.value() if self.inp_cost.value() > 0 else None,  # vacío = desconocido, no 0
                require_cost=False,
                stock=quantity,
                barcode=self.barcode,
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
