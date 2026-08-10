"""Libreta de fiados: alta rápida, abonos e historial."""

from __future__ import annotations

from loguru import logger
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    COLOR_BG,
    COLOR_DANGER,
    COLOR_PRIMARY,
    COLOR_TEXT_MUTED,
    COLOR_WARNING,
    COLOR_WHITE,
)
from zyra.core.formatting import fmt_money
from zyra.services import loans_service
from zyra.services.loans_service import LoanError, LoanRow
from zyra.ui.dialogs import AbonoDialog
from zyra.ui.helpers import cell, confirm, error, warn
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import FormInput, PrimaryButton, SectionCard, StyledTable

WARN_DAYS = 7
DANGER_DAYS = 14


class LoansView(BaseView):
    title = "Libreta de Fiados"

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self.on_change = on_change
        self._pending: list[LoanRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)

        self.build_header(layout)
        layout.addWidget(self._build_form())
        layout.addWidget(self._build_tabs())

        self.refresh()

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_form(self) -> SectionCard:
        card = SectionCard("Anotar nuevo fiado")
        grid = QGridLayout()
        grid.setSpacing(10)

        self.inp_name = FormInput("Nombre del cliente")
        self.inp_phone = FormInput("Teléfono (opcional)")
        self.inp_amount = FormInput("Monto ($)")
        self.inp_notes = FormInput("Qué se llevó / notas")

        for column, (text, widget) in enumerate(
            [
                ("Cliente:", self.inp_name),
                ("Teléfono:", self.inp_phone),
            ]
        ):
            grid.addWidget(_field_label(text), 0, column * 2)
            grid.addWidget(widget, 0, column * 2 + 1)

        for column, (text, widget) in enumerate(
            [
                ("Monto:", self.inp_amount),
                ("Notas:", self.inp_notes),
            ]
        ):
            grid.addWidget(_field_label(text), 1, column * 2)
            grid.addWidget(widget, 1, column * 2 + 1)

        btn_add = PrimaryButton("Anotar Fiado", "📝")
        btn_add.setFixedHeight(42)
        btn_add.clicked.connect(self._add_loan)
        grid.addWidget(btn_add, 2, 3)

        self.inp_amount.returnPressed.connect(self._add_loan)
        self.inp_notes.returnPressed.connect(self._add_loan)

        card.content_layout().addLayout(grid)
        return card

    def _build_tabs(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setStyleSheet(
            f"""
            QTabWidget::pane {{ border:none; }}
            QTabBar::tab {{
                background:{COLOR_BG}; color:{COLOR_TEXT_MUTED};
                padding:8px 20px; border-radius:6px 6px 0 0; font-weight:600;
            }}
            QTabBar::tab:selected {{ background:{COLOR_PRIMARY}; color:{COLOR_WHITE}; }}
            """
        )
        tabs.addTab(self._build_pending_tab(), "⏳ Pendientes")
        tabs.addTab(self._build_history_tab(), "✅ Historial Pagados")
        return tabs

    def _build_pending_tab(self) -> QWidget:
        widget = QWidget()
        widget.setStyleSheet("background:transparent;")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        self.tbl_pending = StyledTable(
            ["ID", "CLIENTE", "TELÉFONO", "TOTAL", "ABONADO", "PENDIENTE", "DÍAS"],
            stretch_column=1,
        )
        self.tbl_pending.cellDoubleClicked.connect(lambda *_: self._register_payment())
        layout.addWidget(self.tbl_pending)

        actions = QHBoxLayout()
        btn_payment = PrimaryButton("Registrar Abono", "💵")
        btn_payment.clicked.connect(self._register_payment)
        btn_paid = PrimaryButton("Marcar Pagado", "✅", variant="success")
        btn_paid.clicked.connect(self._mark_paid)
        actions.addStretch()
        actions.addWidget(btn_payment)
        actions.addWidget(btn_paid)
        layout.addLayout(actions)
        return widget

    def _build_history_tab(self) -> QWidget:
        widget = QWidget()
        widget.setStyleSheet("background:transparent;")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 8, 0, 0)

        self.tbl_history = StyledTable(
            ["ID", "CLIENTE", "TOTAL", "FECHA", "NOTAS"], stretch_column=1
        )
        layout.addWidget(self.tbl_history)
        return widget

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        self._pending = loans_service.list_pending()
        self.tbl_pending.setRowCount(len(self._pending))
        for row, loan in enumerate(self._pending):
            self.tbl_pending.setItem(row, 0, cell(str(loan.id)))
            self.tbl_pending.setItem(row, 1, cell(loan.customer_name))
            self.tbl_pending.setItem(row, 2, cell(loan.phone or "—"))
            self.tbl_pending.setItem(row, 3, cell(fmt_money(loan.amount)))
            self.tbl_pending.setItem(row, 4, cell(fmt_money(loan.amount_paid)))
            self.tbl_pending.setItem(
                row, 5, cell(fmt_money(loan.pending), color=COLOR_DANGER, bold=True)
            )
            self.tbl_pending.setItem(
                row, 6, cell(f"{loan.days_old}d", color=_age_color(loan.days_old))
            )

        history = loans_service.list_paid()
        self.tbl_history.setRowCount(len(history))
        for row, loan in enumerate(history):
            self.tbl_history.setItem(row, 0, cell(str(loan.id)))
            self.tbl_history.setItem(row, 1, cell(loan.customer_name))
            self.tbl_history.setItem(row, 2, cell(fmt_money(loan.amount)))
            self.tbl_history.setItem(
                row,
                3,
                cell(loan.date_paid.strftime("%d/%m/%Y") if loan.date_paid else "—"),
            )
            self.tbl_history.setItem(row, 4, cell(loan.notes))

    def _notify_change(self) -> None:
        self.refresh()
        if self.on_change is not None:
            self.on_change()

    # ── Acciones ─────────────────────────────────────────────────────────

    def _add_loan(self) -> None:
        try:
            amount = float(self.inp_amount.text().strip() or 0)
        except ValueError:
            warn(self, "Monto inválido", "Escribe el monto en números, por ejemplo 150.50")
            return
        try:
            loans_service.create_loan(
                self.inp_name.text(),
                amount,
                self.inp_phone.text().strip(),
                self.inp_notes.text().strip(),
            )
        except LoanError as exc:
            warn(self, "No se pudo anotar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error creando fiado")
            error(self, "Error", str(exc))
            return

        for field in (self.inp_name, self.inp_phone, self.inp_amount, self.inp_notes):
            field.clear()
        self.inp_name.setFocus()
        self._notify_change()

    def _selected_loan(self) -> LoanRow | None:
        row = self.tbl_pending.selected_row()
        if row is None or row >= len(self._pending):
            warn(self, "Selecciona", "Selecciona un fiado primero.")
            return None
        return self._pending[row]

    def _register_payment(self) -> None:
        loan = self._selected_loan()
        if loan is None:
            return
        dialog = AbonoDialog(loan, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            loans_service.register_payment(loan.id, dialog.get_amount())
        except LoanError as exc:
            warn(self, "No se pudo abonar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error registrando abono")
            error(self, "Error", str(exc))
            return
        self._notify_change()

    def _mark_paid(self) -> None:
        loan = self._selected_loan()
        if loan is None:
            return
        if not confirm(
            self,
            "Confirmar",
            f"¿Marcar el fiado de {loan.customer_name} "
            f"({fmt_money(loan.pending)} pendientes) como pagado?",
        ):
            return
        try:
            loans_service.mark_paid(loan.id)
        except LoanError as exc:
            warn(self, "Error", str(exc))
            return
        self._notify_change()


def _field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet(
        f"color:{COLOR_TEXT_MUTED}; font-size:12px; background:transparent;"
    )
    return label


def _age_color(days: int) -> str | None:
    if days > DANGER_DAYS:
        return COLOR_DANGER
    if days > WARN_DAYS:
        return COLOR_WARNING
    return None
