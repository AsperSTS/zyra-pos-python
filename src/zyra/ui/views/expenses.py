"""Control de gastos."""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout

from zyra.config.theme import COLOR_DANGER
from zyra.core.formatting import fmt_money
from zyra.data.models.expenses import EXPENSE_CATEGORIES
from zyra.services import expenses_service
from zyra.services.expenses_service import ExpenseError
from zyra.ui.helpers import cell, error, shadow, warn
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import FormInput, PrimaryButton, SectionCard, StyledCombo, StyledTable

MONTHS_ES = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


class ExpensesView(BaseView):
    title = "Control de Gastos"

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)

        self.build_header(layout)
        layout.addWidget(self._build_form())

        self.lbl_month_total = QLabel()
        self.lbl_month_total.setStyleSheet(
            f"color:{COLOR_DANGER}; font-size:16px; font-weight:700;"
        )
        layout.addWidget(self.lbl_month_total)

        self.table = StyledTable(
            ["ID", "FECHA", "DESCRIPCIÓN", "CATEGORÍA", "MONTO"], stretch_column=2
        )
        shadow(self.table, 10, "#0000000a")
        layout.addWidget(self.table)

        self.refresh()

    def _build_form(self) -> SectionCard:
        card = SectionCard("Registrar Gasto")
        row = QHBoxLayout()
        row.setSpacing(10)

        self.inp_description = FormInput("Descripción del gasto")
        self.inp_amount = FormInput("Monto ($)")
        self.inp_amount.setFixedWidth(120)
        self.cmb_category = StyledCombo(list(EXPENSE_CATEGORIES), min_width=150)

        btn_add = PrimaryButton("Registrar", "＋", COLOR_DANGER)
        btn_add.setFixedHeight(40)
        btn_add.clicked.connect(self._add)

        self.inp_description.returnPressed.connect(self._add)
        self.inp_amount.returnPressed.connect(self._add)

        row.addWidget(self.inp_description, 1)
        row.addWidget(self.inp_amount)
        row.addWidget(self.cmb_category)
        row.addWidget(btn_add)
        card.content_layout().addLayout(row)
        return card

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        now = _dt.date.today()
        total = expenses_service.month_total(now)
        month_name = MONTHS_ES[now.month - 1].capitalize()
        self.lbl_month_total.setText(
            f"Total este mes ({month_name} {now.year}): {fmt_money(total)}"
        )

        expenses = expenses_service.list_expenses()
        self.table.setRowCount(len(expenses))
        for row, expense in enumerate(expenses):
            self.table.setItem(row, 0, cell(str(expense.id)))
            self.table.setItem(row, 1, cell(expense.date.strftime("%d/%m/%Y")))
            self.table.setItem(row, 2, cell(expense.description))
            self.table.setItem(row, 3, cell(expense.category))
            self.table.setItem(
                row, 4, cell(fmt_money(expense.amount), color=COLOR_DANGER, bold=True)
            )

    def _add(self) -> None:
        try:
            amount = float(self.inp_amount.text().strip() or 0)
        except ValueError:
            warn(self, "Monto inválido", "Escribe el monto en números, por ejemplo 350.00")
            return
        try:
            expenses_service.add_expense(
                self.inp_description.text(), amount, self.cmb_category.currentText()
            )
        except ExpenseError as exc:
            warn(self, "No se pudo registrar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error registrando gasto")
            error(self, "Error", str(exc))
            return

        self.inp_description.clear()
        self.inp_amount.clear()
        self.inp_description.setFocus()
        self.refresh()
