"""Entrada de mercancía, con la decisión de precio.

La pantalla donde el dueño decide qué hacer con el precio cuando la mercancía
nueva llegó más cara. Las tres opciones se explican con números concretos, no
con jerga: "vas a ganar $X más por pieza" en vez de "estrategia de precio".

**Ajuste de inventario = lo que contaste.** Antes pedía una "cantidad" que
sólo podía ser positiva, así que un ajuste nunca podía corregir un faltante.
Ahora pide cuántas piezas hay en el anaquel y la app calcula la diferencia.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.data.models.stock import (
    MOVE_ADJUST,
    MOVE_LOSS,
    MOVE_PURCHASE,
    MOVE_REASONS,
    MOVE_RETURN,
    PRICE_ALL,
    PRICE_KEEP,
    PRICE_NEW_ONLY,
    REASON_LABELS,
    REASON_SALE_CANCELLED,
)
from zyra.services import stock_service
from zyra.services.catalog_service import ProductRow
from zyra.services.stock_service import StockError
from zyra.ui.helpers import error, label, warn
from zyra.ui.widgets import (
    Card,
    FormInput,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    StyledCombo,
)

MOVE_OPTIONS = [
    (MOVE_PURCHASE, "Compra a proveedor"),
    (MOVE_RETURN, "Devolución de cliente"),
    (MOVE_ADJUST, "Ajuste de inventario"),
    (MOVE_LOSS, "Merma (se rompió, caducó)"),
]


class StockEntryDialog(QDialog):
    def __init__(self, product: ProductRow, parent=None):
        super().__init__(parent)
        self.product = product
        self.setWindowTitle(f"Entrada — {product.name}")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        # Márgenes de 20 px, no 24: a 543 px de alto el diálogo tiene que caber.
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        layout.setSpacing(SPACE[3])

        heading = label(product.name, role="title")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(
            label(
                f"Código {product.display_code} · "
                f"{fmt_qty(product.stock)} en existencia · "
                f"costo {fmt_money(product.cost_price) if product.cost_known else 'sin costo'} · "
                f"venta {fmt_money(product.sale_price)}",
                role="subtitle",
            )
        )

        form = QFormLayout()
        form.setSpacing(SPACE[2])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.cmb_move = StyledCombo()
        for value, text in MOVE_OPTIONS:
            self.cmb_move.addItem(text, value)

        self.inp_quantity = MoneyInput(placeholder="0")
        self.inp_cost = MoneyInput(product.cost_price if product.cost_known else None)
        self.cmb_reason = StyledCombo()  # motivo de lista; sus opciones dependen del movimiento
        self.inp_supplier = FormInput("Nombre del proveedor (opcional)")
        self.inp_notes = FormInput("Nota (opcional)")

        form.addRow("Movimiento:", self.cmb_move)
        form.addRow("Motivo:", self.cmb_reason)
        form.addRow("Cantidad:", self.inp_quantity)
        self._form = form
        form.addRow("Costo por pieza:", self.inp_cost)
        form.addRow("Proveedor:", self.inp_supplier)
        form.addRow("Nota:", self.inp_notes)
        self.tabs = QTabWidget()
        entry_page = QWidget()
        entry_layout = QVBoxLayout(entry_page)
        entry_layout.addLayout(form)
        self.tabs.addTab(entry_page, "Movimiento")
        self.price_card = self._build_price_section()
        self.tabs.addTab(self.price_card, "Precio y margen")
        layout.addWidget(self.tabs)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_save = PrimaryButton("Registrar entrada", "entrada")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        self.inp_cost.textChanged.connect(self._update_price_hint)
        self.inp_quantity.textChanged.connect(self._update_price_hint)
        self.inp_new_price.textChanged.connect(self._update_price_hint)
        self._last_reason: dict[str, str] = {}
        self.cmb_reason.currentIndexChanged.connect(
            lambda _i: self._last_reason.__setitem__(self.cmb_move.currentData(), self.cmb_reason.currentData())
        )
        self.cmb_move.currentIndexChanged.connect(self._update_visibility)

        self.lbl_adjust = label("", role="caption")
        self.lbl_adjust.setWordWrap(True)
        entry_layout.addWidget(self.lbl_adjust)
        entry_layout.addStretch()
        self.inp_quantity.textChanged.connect(self._update_adjust_hint)

        self._update_visibility()
        self.inp_quantity.setFocus()

    def _build_price_section(self) -> Card:
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[3])

        layout.addWidget(label("¿QUÉ HACEMOS CON EL PRECIO?", role="overline"))

        self.price_group = QButtonGroup(self)
        self.radio_keep = QRadioButton("Dejarlo como está")
        self.radio_all = QRadioButton("Subirlo ya, para todo el stock")
        self.radio_new = QRadioButton(
            "Subirlo sólo cuando se acabe lo que ya tenía"
        )
        self.radio_keep.setChecked(True)

        for index, radio in enumerate(
            (self.radio_keep, self.radio_all, self.radio_new)
        ):
            self.price_group.addButton(radio, index)
            layout.addWidget(radio)
            radio.toggled.connect(self._update_visibility)

        price_row = QHBoxLayout()
        self.lbl_new_price = label("Precio nuevo:", role="caption")
        self.inp_new_price = MoneyInput(self.product.sale_price)
        price_row.addWidget(self.lbl_new_price)
        price_row.addWidget(self.inp_new_price, 1)
        layout.addLayout(price_row)

        self.lbl_hint = label("", role="caption")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)
        return card

    # ── Estado ───────────────────────────────────────────────────────────

    def _strategy(self) -> str:
        if self.radio_all.isChecked():
            return PRICE_ALL
        if self.radio_new.isChecked():
            return PRICE_NEW_ONLY
        return PRICE_KEEP

    def _update_visibility(self) -> None:
        move = self.cmb_move.currentData()
        reasons = [(r, REASON_LABELS[r]) for r in MOVE_REASONS[move] if r != REASON_SALE_CANCELLED]
        self.cmb_reason.set_options(reasons, current=None)
        self.cmb_reason.setCurrentIndex(max(0, self.cmb_reason.findData(self._last_reason.get(move))))
        self._form.setRowVisible(self.cmb_reason, move != MOVE_PURCHASE)  # una compra solo tiene un motivo
        is_purchase = move in (MOVE_PURCHASE, MOVE_RETURN)
        # Costo y proveedor sólo significan algo si entra mercancía: en una
        # merma o un conteo eran campos de más que confundían.
        self._form.setRowVisible(self.inp_cost, is_purchase)
        self._form.setRowVisible(self.inp_supplier, move == MOVE_PURCHASE)
        # El precio sólo se decide cuando entra mercancía comprada.
        self.tabs.setTabEnabled(1, is_purchase)
        if not is_purchase:
            self.tabs.setCurrentIndex(0)
        self.lbl_adjust.setVisible(move == MOVE_ADJUST)

        field_label = self._form.labelForField(self.inp_quantity)
        texts = {
            MOVE_ADJUST: ("Cantidad contada:", "Guardar conteo", "Cantidad en el anaquel"),
            MOVE_LOSS: ("Piezas perdidas:", "Registrar merma", "0"),
        }
        caption, button, placeholder = texts.get(move, ("Cantidad:", "Registrar entrada", "0"))
        if field_label is not None:
            field_label.setText(caption)
        self.btn_save.setText(button)
        self.inp_quantity.setPlaceholderText(placeholder)
        self._update_adjust_hint()

        changing = self._strategy() != PRICE_KEEP
        self.lbl_new_price.setVisible(changing)
        self.inp_new_price.setVisible(changing)
        self._update_price_hint()

    def _update_price_hint(self) -> None:
        strategy = self._strategy()
        cost = self.inp_cost.value()
        quantity = self.inp_quantity.value()

        if strategy == PRICE_KEEP:
            if cost > self.product.cost_price > 0:
                extra = cost - self.product.cost_price
                margin = self.product.sale_price - cost
                tone = DANGER if margin <= 0 else WARNING
                self.lbl_hint.setText(
                    f"El costo aumenta {fmt_money(extra)} por pieza y el precio de venta no cambia. "
                    f"La utilidad sería de {fmt_money(margin)} por pieza."
                )
                self.lbl_hint.setStyleSheet(f"color:{tone};")
            else:
                self.lbl_hint.setText("")
            return

        new_price = self.inp_new_price.value()
        if abs(new_price - (self.product.sale_price or 0.0)) < 0.005:
            # Con el precio de siempre, "sube solo a $55" (el mismo) confundía.
            self.lbl_hint.setText(
                f"Hoy se vende a {fmt_money(self.product.sale_price)}. Escriba el precio nuevo."
            )
            self.lbl_hint.setStyleSheet(f"color:{WARNING};")
            return
        if new_price <= 0:
            self.lbl_hint.setText("Escriba el precio nuevo.")
            self.lbl_hint.setStyleSheet(f"color:{WARNING};")
            return

        profit = new_price - cost
        if strategy == PRICE_ALL:
            affected = (self.product.stock or 0) + quantity
            self.lbl_hint.setText(
                f"Desde ahora todo se vende a {fmt_money(new_price)} "
                f"({fmt_qty(affected)} piezas). Ganarías {fmt_money(profit)} por pieza."
            )
        else:
            self.lbl_hint.setText(
                f"Las {fmt_qty(self.product.stock)} piezas que ya tenías se siguen "
                f"vendiendo a {fmt_money(self.product.sale_price)}. Cuando se acaben, "
                f"el precio sube solo a {fmt_money(new_price)}."
            )
        self.lbl_hint.setStyleSheet(f"color:{SUCCESS if profit > 0 else DANGER};")

    # ── Guardar ──────────────────────────────────────────────────────────

    def _update_adjust_hint(self) -> None:
        if self.cmb_move.currentData() != MOVE_ADJUST or not self.inp_quantity.text().strip():
            self.lbl_adjust.setText("")
            return
        diferencia = self.inp_quantity.value() - (self.product.stock or 0)
        if abs(diferencia) < 0.0005:
            texto, color = "Coincide con el sistema: no hay nada que ajustar.", SUCCESS
        elif diferencia < 0:
            texto, color = f"Faltan {fmt_qty(-diferencia)} piezas contra el sistema.", DANGER
        else:
            texto, color = f"Sobran {fmt_qty(diferencia)} piezas contra el sistema.", WARNING
        self.lbl_adjust.setText(texto)
        self.lbl_adjust.setStyleSheet(f"color:{color};")

    def _save(self) -> None:
        if self.cmb_move.currentData() == MOVE_ADJUST:
            self._save_count()
            return

        quantity = self.inp_quantity.value()
        if quantity <= 0:
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta la cantidad", "¿Cuántas piezas entraron?")
            self.inp_quantity.setFocus()
            return

        strategy = self._strategy()
        try:
            stock_service.register_entry(
                product_id=self.product.id,
                quantity=quantity,
                unit_cost=self.inp_cost.value() if self.inp_cost.value() > 0 else None,  # vacío = desconocido
                move_type=self.cmb_move.currentData(),
                price_strategy=strategy,
                new_sale_price=(
                    self.inp_new_price.value() if strategy != PRICE_KEEP else None
                ),
                supplier=self.inp_supplier.text(),
                notes=self.inp_notes.text(),
                reason=self.cmb_reason.currentData(),
            )
        except StockError as exc:
            warn(self, "No se pudo registrar", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error registrando entrada de stock")
            error(self, "Error", str(exc))
            return

        self.accept()

    def _save_count(self) -> None:
        if not self.inp_quantity.text().strip():
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta el conteo", "Escriba la cantidad contada, aunque sea 0.")
            self.inp_quantity.setFocus()
            return
        try:
            stock_service.adjust_stock(
                self.product.id, self.inp_quantity.value(), self.inp_notes.text(), reason=self.cmb_reason.currentData()
            )
        except StockError as exc:
            warn(self, "No se pudo ajustar", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error ajustando existencia")
            error(self, "Error", str(exc))
            return
        self.accept()
