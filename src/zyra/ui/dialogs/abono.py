"""Registrar un abono a un fiado o crédito.

Arriba, en la tarjeta oscura, lo que se debe: es el número que el cajero le dice
al cliente. Debajo, montos de un clic (**un pago** del calendario, **la mitad**,
**todo**) y, mientras se escribe, cuánto **quedaría debiendo**. Un abono de más
se avisa ahí mismo y el botón no deja registrarlo.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QVBoxLayout

from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.core.formatting import fmt_money
from zyra.services.loans_service import LoanRow
from zyra.ui.helpers import label
from zyra.ui.responsive import FlowLayout
from zyra.ui.widgets import (
    ChipButton,
    FormInput,
    KPICard,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
)


class AbonoDialog(QDialog):
    def __init__(self, loan: LoanRow, parent=None):
        super().__init__(parent)
        self.loan = loan
        self.pending = loan.pending
        self.setWindowTitle(f"Abono — {loan.customer_name}")
        self.setMinimumWidth(540)

        layout = QVBoxLayout(self)
        # Un escalón menos de aire: con letra ancha, los montos rápidos tienen que
        # caber en una sola fila.
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        layout.setSpacing(SPACE[2])

        layout.addWidget(label(loan.customer_name, role="title"))
        detalle = [parte for parte in (loan.item_description or loan.notes, loan.progress_label, loan.phone and f"Tel. {loan.phone}") if parte]
        if detalle:
            subtitle = label(" · ".join(detalle), role="subtitle")
            subtitle.setWordWrap(True)
            layout.addWidget(subtitle)

        layout.addWidget(
            KPICard("Debe", fmt_money(self.pending), "fiado", subtitle=f"de {fmt_money(loan.amount)} en total", hero=True)
        )

        quick = FlowLayout(margin=0, spacing=SPACE[2])
        for text, amount in self._quick_amounts():
            chip = ChipButton(text, checkable=False)
            chip.clicked.connect(lambda _c=False, a=amount: self.inp_amount.setText(f"{a:.2f}"))
            quick.addWidget(chip)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.inp_amount = MoneyInput(placeholder=f"Máximo {fmt_money(self.pending)}")
        self.inp_amount.textChanged.connect(self._validate)
        self.inp_notes = FormInput("Opcional: abonó en la tarde")
        form.addRow("Abona:", self.inp_amount)
        form.addRow("Nota:", self.inp_notes)
        layout.addLayout(quick)
        layout.addLayout(form)

        self.lbl_hint = label("", role="caption")
        self.lbl_hint.setWordWrap(True)
        layout.addWidget(self.lbl_hint)

        row = QHBoxLayout()
        row.setSpacing(SPACE[3])
        row.addStretch()
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.clicked.connect(self.reject)
        self.btn_ok = PrimaryButton("Registrar abono", "efectivo")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        row.addWidget(btn_cancel)
        row.addWidget(self.btn_ok)
        layout.addLayout(row)

        self._validate()
        self.inp_amount.setFocus()

    def _quick_amounts(self) -> list[tuple[str, float]]:
        """Un pago del calendario (si es a plazos), la mitad y todo."""
        amounts: list[tuple[str, float]] = []
        loan = self.loan
        if loan.is_fixed_term and loan.installment_count:
            # `amount` ya es lo financiado (sin enganche), igual que el calendario.
            pago = round(loan.amount / loan.installment_count, 2)
            if 0 < pago < self.pending:
                amounts.append((f"1 pago {fmt_money(pago)}", pago))
        mitad = round(self.pending / 2, 2)
        if mitad >= 1 and not any(abs(a - mitad) < 0.01 for _t, a in amounts):
            amounts.append((f"Mitad {fmt_money(mitad)}", mitad))
        amounts.append((f"Todo {fmt_money(self.pending)}", round(self.pending, 2)))
        return amounts

    def _validate(self) -> None:
        """Avisa antes de aceptar, en vez de rechazar después con un popup."""
        amount = self.inp_amount.value()
        if amount <= 0:
            self.lbl_hint.setText("")
            self.btn_ok.setEnabled(False)
        elif amount > self.pending + 0.001:
            self.lbl_hint.setText(f"Excede el saldo pendiente por {fmt_money(amount - self.pending)}.")
            self.lbl_hint.setStyleSheet(f"color:{DANGER};")
            self.btn_ok.setEnabled(False)
        else:
            restante = self.pending - amount
            if restante < 0.005:
                self.lbl_hint.setText("Con esto queda liquidado.")
                self.lbl_hint.setStyleSheet(f"color:{SUCCESS};")
            else:
                self.lbl_hint.setText(f"Quedaría debiendo {fmt_money(restante)}.")
                self.lbl_hint.setStyleSheet("")
            self.btn_ok.setEnabled(True)

    def get_amount(self) -> float:
        return self.inp_amount.value()

    @property
    def amount(self) -> float:
        return self.inp_amount.value()

    @property
    def notes(self) -> str:
        return self.inp_notes.text().strip()
