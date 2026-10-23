"""Descuento a un renglón o a toda la cuenta: un porcentaje o un monto, con el resultado a la vista antes de aplicar.

No pide permiso ni contraseña: quien cobra decide (en la tienda es la misma persona que la dueña).
"""

from __future__ import annotations

from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QRadioButton, QVBoxLayout

from zyra.config.theme import SPACE
from zyra.core.discounts import AMOUNT, PERCENT, Discount, DiscountError
from zyra.core.formatting import fmt_money
from zyra.core.money import from_cents, to_cents
from zyra.ui.helpers import label
from zyra.ui.widgets import MoneyInput, PrimaryButton, SecondaryButton


class DiscountDialog(QDialog):
    """Resultado en `.discount` (un `Discount`) o `.removed` si se eligió quitar el que había."""

    def __init__(self, title: str, base: float, current: Discount | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)
        self.base = base
        self.discount: Discount | None = None
        self.removed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        layout.setSpacing(SPACE[3])
        layout.addWidget(label(title, role="title"))
        layout.addWidget(label(f"Importe actual: {fmt_money(base)}", role="subtitle"))

        kinds = QHBoxLayout()
        self.rad_pct = QRadioButton("Porcentaje (%)")
        self.rad_amount = QRadioButton("Monto ($)")
        group = QButtonGroup(self)
        for radio in (self.rad_pct, self.rad_amount):
            group.addButton(radio)
            kinds.addWidget(radio)
            radio.toggled.connect(lambda _c: self._preview())
        layout.addLayout(kinds)

        self.inp_value = MoneyInput(placeholder="0")
        self.inp_value.textChanged.connect(lambda _t: self._preview())
        self.inp_value.returnPressed.connect(self._apply)
        layout.addWidget(self.inp_value)

        self.lbl_preview = label("", role="caption")
        self.lbl_preview.setWordWrap(True)
        layout.addWidget(self.lbl_preview)

        buttons = QHBoxLayout()
        if current is not None:
            btn_remove = SecondaryButton("Quitar descuento")
            btn_remove.clicked.connect(self._remove)
            buttons.addWidget(btn_remove)
        buttons.addStretch()
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = PrimaryButton("Aplicar")
        self.btn_ok.clicked.connect(self._apply)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(self.btn_ok)
        layout.addLayout(buttons)

        if current is not None and current.kind == AMOUNT:
            self.rad_amount.setChecked(True)
        else:
            self.rad_pct.setChecked(True)
        if current is not None:
            self.inp_value.setText(f"{current.value:g}")
        self._preview()

    def _read(self) -> Discount | None:
        value = self.inp_value.value()
        if value <= 0:
            return None
        return Discount(PERCENT if self.rad_pct.isChecked() else AMOUNT, value)

    def _preview(self) -> None:
        try:
            discount = self._read()
            if discount is None:
                self.lbl_preview.setText("Escriba el descuento.")
                self.btn_ok.setEnabled(False)
                return
            off = from_cents(discount.cents_off(to_cents(self.base)))
        except DiscountError as exc:
            self.lbl_preview.setText(str(exc))
            self.btn_ok.setEnabled(False)
            return
        self.lbl_preview.setText(f"Se descuentan {fmt_money(off)}: quedan {fmt_money(self.base - off)}.")
        self.btn_ok.setEnabled(True)

    def _apply(self) -> None:
        if not self.btn_ok.isEnabled():
            return
        self.discount = self._read()
        self.accept()

    def _remove(self) -> None:
        self.removed = True
        self.accept()
