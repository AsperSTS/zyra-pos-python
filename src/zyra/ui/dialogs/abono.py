"""Registro de un abono parcial a un fiado."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from zyra.config.theme import COLOR_DANGER, COLOR_TEXT_MUTED
from zyra.core.formatting import fmt_money
from zyra.services.loans_service import LoanRow
from zyra.ui.widgets import FormInput, MoneyInput, PrimaryButton, SecondaryButton


class AbonoDialog(QDialog):
    def __init__(self, loan: LoanRow, parent=None):
        super().__init__(parent)
        self.loan = loan
        self.pending = loan.pending
        self.setWindowTitle(f"Abono — {loan.customer_name}")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        balance = QLabel(f"Saldo pendiente: {fmt_money(self.pending)}")
        balance.setStyleSheet(
            f"font-size:18px; font-weight:700; color:{COLOR_DANGER};"
        )
        layout.addWidget(balance)

        caption = QLabel("Monto del abono ($):")
        caption.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        layout.addWidget(caption)

        self.inp_amount = MoneyInput(placeholder=f"Máximo {fmt_money(self.pending)}")
        self.inp_amount.textChanged.connect(self._validate)
        layout.addWidget(self.inp_amount)

        self.lbl_hint = QLabel()
        self.lbl_hint.setStyleSheet(f"color:{COLOR_DANGER}; font-size:11px;")
        layout.addWidget(self.lbl_hint)

        note_caption = QLabel("Nota (opcional):")
        note_caption.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        layout.addWidget(note_caption)
        self.inp_notes = FormInput("Ej: abonó en la tarde")
        layout.addWidget(self.inp_notes)

        self.btn_ok = PrimaryButton("Registrar abono", variant="success")
        self.btn_ok.setMinimumHeight(42)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(42)
        btn_cancel.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(btn_cancel)
        row.addWidget(self.btn_ok)
        layout.addLayout(row)

        self._validate()
        self.inp_amount.setFocus()

    def _validate(self) -> None:
        """Avisa antes de aceptar, en vez de rechazar después con un popup."""
        amount = self.inp_amount.value()
        if amount <= 0:
            self.lbl_hint.setText("")
            self.btn_ok.setEnabled(False)
        elif amount > self.pending + 0.001:
            self.lbl_hint.setText(
                f"El abono excede el saldo por {fmt_money(amount - self.pending)}."
            )
            self.btn_ok.setEnabled(False)
        else:
            self.lbl_hint.setText("")
            self.btn_ok.setEnabled(True)

    def get_amount(self) -> float:
        return self.inp_amount.value()

    @property
    def amount(self) -> float:
        return self.inp_amount.value()

    @property
    def notes(self) -> str:
        return self.inp_notes.text().strip()
