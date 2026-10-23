"""Cobro: forma de pago, montos rápidos y cambio.

## Pensado para no teclear

- **Formas de pago en píldoras**, no en un combo: las cuatro opciones siempre
  a la vista, un clic cada una (Hick: pocas opciones visibles se deciden más
  rápido que abrir una lista).
- **Montos rápidos**: con un total de $187 aparecen *Exacto · $190 · $200 ·
  $500*. Lo normal es que el cliente pague con un billete; picar el botón es
  más rápido y no hay dedazos al capturar.
- **El cambio en grande**: es el número que el cajero tiene que leer mientras
  cuenta monedas, así que es lo más visible del diálogo después del total.
- **Enter cobra**. Si falta dinero, el botón se deshabilita y dice cuánto falta.

## La ventana no cambia de tamaño

Cada forma de pago tiene su panel en un `QStackedWidget`. Antes se escondían
widgets sueltos y la ventana se quedaba del tamaño anterior: al elegir
*Tarjeta*, la tarjeta del total se estiraba a media ventana y quedaban huecos
enormes. Ahora mide siempre lo mismo y los botones no brincan de lugar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, DANGER_BG, INK, LIME_SOFT, SPACE, SUCCESS
from zyra.core.formatting import fmt_money
from zyra.data.models.sales import PAYMENT_CASH, PAYMENT_CREDIT
from zyra.services import auth_service
from zyra.services.sales_service import suggest_cash_amounts
from zyra.ui.helpers import label
from zyra.ui.widgets import (
    Card,
    ChipButton,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    SuggestingLineEdit,
)

#: (valor que guarda el servicio, etiqueta, ícono)
METHODS = [
    (PAYMENT_CASH, "Efectivo", "efectivo"),
    ("tarjeta", "Tarjeta", "tarjeta"),
    ("transferencia", "Transferencia", "transferencia"),
    (PAYMENT_CREDIT, "Fiado", "fiado"),
]


class PaymentDialog(QDialog):
    def __init__(self, total: float, parent=None):
        super().__init__(parent)
        self.total = total
        self._method = PAYMENT_CASH
        self.setWindowTitle("Cobrar")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])
        # La ventana mide lo que pide su contenido, ni más ni menos.
        layout.setSizeConstraint(QLayout.SetFixedSize)

        layout.addWidget(self._build_total())
        layout.addLayout(self._build_methods())

        self.panels = QStackedWidget()
        layout.addWidget(self.panels)

        # ── Efectivo ─────────────────────────────────────────────────────
        cash_page = QWidget()
        self.cash_box = QVBoxLayout(cash_page)
        self.cash_box.setContentsMargins(0, 0, 0, 0)
        self.cash_box.setSpacing(SPACE[3])
        self.lbl_received = label("¿Con cuánto paga?", role="overline")
        self.cash_box.addWidget(self.lbl_received)
        self.inp_paid = MoneyInput(total)
        self.inp_paid.setAccessibleName("Monto recibido")
        self.inp_paid.textChanged.connect(self._recalculate)
        self.cash_box.addWidget(self.inp_paid)

        self.quick_grid = QGridLayout()
        self.quick_grid.setSpacing(SPACE[2])
        self._quick_buttons: list[ChipButton] = []
        for index, amount in enumerate(suggest_cash_amounts(total)):
            text = "Exacto" if index == 0 else fmt_money(amount).replace(".00", "")
            chip = ChipButton(text, checkable=False)
            chip.setToolTip(fmt_money(amount))
            chip.clicked.connect(lambda _c=False, a=amount: self._set_paid(a))
            self.quick_grid.addWidget(chip, 0, index)
            self._quick_buttons.append(chip)
        self.cash_box.addLayout(self.quick_grid)

        self.change_card = Card(elevated=False)
        change_layout = QHBoxLayout(self.change_card)
        change_layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        self.lbl_change_caption = label("Cambio", role="section")
        self.lbl_change = label("")
        self.lbl_change.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        change_layout.addWidget(self.lbl_change_caption)
        change_layout.addStretch()
        change_layout.addWidget(self.lbl_change)
        self.cash_box.addWidget(self.change_card)
        self.cash_box.addStretch()
        self.panels.addWidget(cash_page)

        # ── Tarjeta / transferencia ──────────────────────────────────────
        other_page = QWidget()
        other_box = QVBoxLayout(other_page)
        other_box.setContentsMargins(0, 0, 0, 0)
        other_box.setSpacing(SPACE[2])
        other_box.addWidget(label("Antes de confirmar", role="overline"))
        self.lbl_other_hint = label("", role="subtitle")
        self.lbl_other_hint.setWordWrap(True)
        other_box.addWidget(self.lbl_other_hint)
        other_box.addStretch()
        self.panels.addWidget(other_page)

        # ── Fiado ────────────────────────────────────────────────────────
        credit_page = QWidget()
        self.credit_box = QVBoxLayout(credit_page)
        self.credit_box.setContentsMargins(0, 0, 0, 0)
        self.credit_box.setSpacing(SPACE[2])
        self.lbl_customer = label("¿A nombre de quién?", role="overline")
        self.inp_customer = SuggestingLineEdit("NOMBRE DEL CLIENTE")
        self.inp_customer.setAccessibleName("Cliente del fiado")
        self._load_customers()
        self.inp_customer.textChanged.connect(self._recalculate)
        self.lbl_credit_hint = label(
            "Queda anotado en Créditos. Si ya tiene fiados, se suma a su cuenta.",
            role="caption",
        )
        self.lbl_credit_hint.setWordWrap(True)
        for widget in (self.lbl_customer, self.inp_customer, self.lbl_credit_hint):
            self.credit_box.addWidget(widget)
        self.credit_box.addStretch()
        self.panels.addWidget(credit_page)

        # ── Botones ──────────────────────────────────────────────────────
        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        cancel = SecondaryButton("Cancelar")
        cancel.setMinimumHeight(52)
        cancel.clicked.connect(self.reject)
        self.btn_ok = PrimaryButton("Cobrar", "confirmar")
        self.btn_ok.setProperty("size", "lg")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        # Como en Eleventa: F1 y F2 cobran desde la ventana de cobro (allá F1
        # además imprime; aquí igual, hasta que haya impresión de tickets).
        # Se respeta si el botón está deshabilitado: falta dinero o el nombre.
        for key in ("F1", "F2", "F12"):
            QShortcut(QKeySequence(key), self, lambda: self.btn_ok.isEnabled() and self.btn_ok.click())
        buttons.addWidget(cancel, 1)
        buttons.addWidget(self.btn_ok, 2)
        layout.addLayout(buttons)

        self._select_method(PAYMENT_CASH)
        self.inp_paid.selectAll()
        self.inp_paid.setFocus()

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_total(self) -> Card:
        card = Card(elevated=False, hero=True)
        row = QHBoxLayout(card)
        row.setContentsMargins(SPACE[6], SPACE[5], SPACE[6], SPACE[5])
        column = QVBoxLayout()
        column.setSpacing(2)
        caption = label("Total a cobrar")
        caption.setStyleSheet("color:#C9CCD3; font-size:13px;")
        amount = label(fmt_money(self.total))
        amount.setStyleSheet("color:#FFFFFF; font-size:36px; font-weight:600;")
        amount.setAccessibleName(f"Total a cobrar {fmt_money(self.total)}")
        column.addWidget(caption)
        column.addWidget(amount)
        row.addLayout(column)
        row.addStretch()
        return card

    def _build_methods(self) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(SPACE[2])
        box.addWidget(label("Forma de pago", role="overline"))

        grid = QGridLayout()
        grid.setSpacing(SPACE[2])
        self._method_group = QButtonGroup(self)
        self._method_group.setExclusive(True)
        self._method_buttons: dict[str, ChipButton] = {}
        allowed_credit = auth_service.can("crear_fiado")

        for index, (value, text, icon) in enumerate(METHODS):
            chip = ChipButton(text, icon)
            chip.setMinimumHeight(52)
            if value == PAYMENT_CREDIT and not allowed_credit:
                chip.setEnabled(False)
                chip.setToolTip("Su rol no puede dar fiado")
            self._method_group.addButton(chip)
            self._method_buttons[value] = chip
            chip.clicked.connect(lambda _c=False, v=value: self._select_method(v))
            grid.addWidget(chip, 0, index)
        box.addLayout(grid)
        return box

    def _load_customers(self) -> None:
        try:
            from zyra.services import loans_service

            self.inp_customer.set_suggestions(loans_service.customer_names())
        except Exception:
            # Sin sugerencias se puede cobrar igual.
            pass

    # ── Estado ───────────────────────────────────────────────────────────

    def _select_method(self, method: str) -> None:
        self._method = method
        self._method_buttons[method].setChecked(True)

        is_cash = method == PAYMENT_CASH
        is_credit = method == PAYMENT_CREDIT
        self.panels.setCurrentIndex(0 if is_cash else 2 if is_credit else 1)

        if is_credit:
            self.inp_customer.setFocus()
        elif is_cash:
            self.inp_paid.setFocus()
            self.inp_paid.selectAll()
        else:
            self.lbl_other_hint.setText(
                f"Cobre {fmt_money(self.total)} en la terminal y espere el comprobante."
                if method == "tarjeta"
                else f"Revise que la transferencia de {fmt_money(self.total)} ya llegó a su cuenta."
            )
            self.btn_ok.setFocus()

        self._recalculate()

    def _set_paid(self, amount: float) -> None:
        self.inp_paid.setText(f"{amount:.2f}")
        self.btn_ok.setFocus()

    def _recalculate(self) -> None:
        """Muestra el cambio y bloquea el cobro si algo falta."""
        if self._method == PAYMENT_CREDIT:
            has_customer = bool(self.inp_customer.text().strip())
            self.btn_ok.setEnabled(has_customer)
            self.btn_ok.setText("Anotar fiado" if has_customer else "Escriba el nombre")
            return

        if self._method != PAYMENT_CASH:
            self.btn_ok.setEnabled(True)
            self.btn_ok.setText(f"Cobrar {fmt_money(self.total)}")
            return

        paid = self.inp_paid.value()
        change = paid - self.total
        enough = change >= -0.001

        if enough:
            self.lbl_change_caption.setText("Cambio")
            self.lbl_change.setText(fmt_money(max(0.0, change)))
            self.lbl_change.setStyleSheet(f"color:{SUCCESS if change > 0.001 else INK}; font-size:30px; font-weight:600;")
            self.change_card.setStyleSheet(f"#ZyraCard {{ background:{LIME_SOFT}; border-color:{LIME_SOFT}; }}")
            self.btn_ok.setText("Cobrar")
        else:
            self.lbl_change_caption.setText("Faltan")
            self.lbl_change.setText(fmt_money(abs(change)))
            self.lbl_change.setStyleSheet(f"color:{DANGER}; font-size:30px; font-weight:600;")
            self.change_card.setStyleSheet(f"#ZyraCard {{ background:{DANGER_BG}; border-color:{DANGER_BG}; }}")
            self.btn_ok.setText(f"Faltan {fmt_money(abs(change))}")
        self.btn_ok.setEnabled(enough)

    # ── Resultado ────────────────────────────────────────────────────────

    def get_values(self) -> tuple[str, float, str]:
        """(método, monto recibido, nombre del cliente si es fiado)."""
        method = self._method
        paid = (
            self.inp_paid.value(self.total)
            if method == PAYMENT_CASH
            else 0.0 if method == PAYMENT_CREDIT else self.total
        )
        customer = self.inp_customer.text().strip() if method == PAYMENT_CREDIT else ""
        return method, paid, customer
