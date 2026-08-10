"""Diálogo de cobro con cálculo de cambio."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout

from zyra.config.theme import (
    COLOR_DANGER,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
)
from zyra.core.formatting import fmt_money
from zyra.data.models.sales import PAYMENT_CREDIT
from zyra.ui.widgets import (
    FormInput,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    StyledCombo,
)

METHOD_LABELS = ["Efectivo", "Tarjeta", "Transferencia", "Fiado"]


class PaymentDialog(QDialog):
    def __init__(self, total: float, parent=None):
        super().__init__(parent)
        self.total = total
        self.setWindowTitle("Cobrar Venta")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)

        caption = QLabel("Total a cobrar")
        caption.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        total_label = QLabel(fmt_money(total))
        total_label.setStyleSheet(
            f"color:{COLOR_PRIMARY}; font-size:36px; font-weight:800;"
        )
        layout.addWidget(caption)
        layout.addWidget(total_label)

        method_caption = QLabel("Método de pago")
        method_caption.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        self.cmb_method = StyledCombo(METHOD_LABELS)
        self.cmb_method.currentTextChanged.connect(self._on_method_change)
        layout.addWidget(method_caption)
        layout.addWidget(self.cmb_method)

        # ── Efectivo: monto recibido y cambio ────────────────────────────
        self.lbl_paid = QLabel("Monto recibido ($)")
        self.lbl_paid.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        self.inp_paid = MoneyInput(total)
        self.inp_paid.textChanged.connect(self._recalculate_change)
        self.lbl_change = QLabel()
        layout.addWidget(self.lbl_paid)
        layout.addWidget(self.inp_paid)
        layout.addWidget(self.lbl_change)

        # ── Fiado: a nombre de quién ─────────────────────────────────────
        self.lbl_customer = QLabel("Cliente del fiado")
        self.lbl_customer.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:12px;")
        self.inp_customer = FormInput("Nombre del cliente")
        layout.addWidget(self.lbl_customer)
        layout.addWidget(self.inp_customer)

        self.btn_ok = PrimaryButton("✓  Cobrar", variant="success")
        self.btn_ok.setMinimumHeight(44)
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(44)
        btn_cancel.clicked.connect(self.reject)
        layout.addWidget(self.btn_ok)
        layout.addWidget(btn_cancel)

        self._on_method_change(self.cmb_method.currentText())
        self.inp_paid.selectAll()
        self.inp_paid.setFocus()

    # ── Estado ───────────────────────────────────────────────────────────

    def _on_method_change(self, method: str) -> None:
        is_cash = method == "Efectivo"
        is_credit = method == "Fiado"
        for widget in (self.lbl_paid, self.inp_paid, self.lbl_change):
            widget.setVisible(is_cash)
        for widget in (self.lbl_customer, self.inp_customer):
            widget.setVisible(is_credit)
        self.adjustSize()
        self._recalculate_change()

    def _recalculate_change(self) -> None:
        """Bloquea el cobro si el efectivo recibido no alcanza."""
        if self.cmb_method.currentText() != "Efectivo":
            self.btn_ok.setEnabled(True)
            return
        paid = self.inp_paid.value()
        change = paid - self.total
        enough = change >= -0.001
        color = COLOR_SUCCESS if enough else COLOR_DANGER
        text = (
            f"Cambio: {fmt_money(max(0.0, change))}"
            if enough
            else f"Faltan: {fmt_money(abs(change))}"
        )
        self.lbl_change.setText(text)
        self.lbl_change.setStyleSheet(
            f"color:{color}; font-size:20px; font-weight:700;"
        )
        self.btn_ok.setEnabled(enough)

    # ── Resultado ────────────────────────────────────────────────────────

    def get_values(self) -> tuple[str, float, str]:
        """(método, monto recibido, nombre del cliente si es fiado)."""
        method = self.cmb_method.currentText().lower()
        paid = self.inp_paid.value(self.total) if method == "efectivo" else self.total
        customer = (
            self.inp_customer.text().strip() if method == PAYMENT_CREDIT else ""
        )
        return method, paid, customer
