"""Créditos: fiados sueltos y pagos a plazos, con seguimiento."""

from __future__ import annotations

from loguru import logger
from PySide6.QtWidgets import QDialog, QHBoxLayout, QTabWidget, QVBoxLayout, QWidget

from zyra.config.theme import ACCENT_500, DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money
from zyra.services import loans_service
from zyra.services.loans_service import LoanError, LoanRow
from zyra.ui.dialogs import AbonoDialog, CreditDialog, ScheduleDialog
from zyra.ui.helpers import ALIGN_RIGHT, cell, confirm, error, label, money_cell, warn
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Card,
    FormInput,
    KPICard,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    TableWithEmptyState,
    UpperLineEdit,
)

WARN_DAYS = 7
DANGER_DAYS = 14


class LoansView(BaseView):
    title = "Créditos"
    subtitle = "Fiados y pagos a plazos"

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self.on_change = on_change
        self._current: list[LoanRow] = []

        layout = self.build_root()
        header = self.build_header(layout)

        btn_credit = PrimaryButton("Crédito a plazos", "📅", variant="dark")
        btn_credit.setToolTip("Un artículo que se paga en abonos con fecha")
        btn_credit.clicked.connect(self.new_credit)
        header.addWidget(btn_credit)

        self.metrics = ResponsiveGrid(min_item_width=200)
        layout.addWidget(self.metrics)

        layout.addWidget(self._build_quick_form())
        layout.addWidget(self._build_tabs(), 1)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_quick_form(self) -> Card:
        """Anotar un fiado suelto. Lo más común, así que va a la mano."""
        card = Card()
        row = QHBoxLayout(card)
        row.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        row.setSpacing(SPACE[3])

        self.inp_name = UpperLineEdit("NOMBRE DEL CLIENTE")
        self.inp_phone = FormInput("Teléfono")
        self.inp_phone.setMaximumWidth(150)
        self.inp_amount = MoneyInput()
        self.inp_amount.setMaximumWidth(140)
        self.inp_notes = FormInput("Qué se llevó")

        btn_add = PrimaryButton("Anotar fiado", "📝")
        btn_add.clicked.connect(self._add_loan)
        for field in (self.inp_amount, self.inp_notes):
            field.returnPressed.connect(self._add_loan)

        row.addWidget(label("Fiado rápido:", role="caption"))
        row.addWidget(self.inp_name, 2)
        row.addWidget(self.inp_phone)
        row.addWidget(self.inp_amount)
        row.addWidget(self.inp_notes, 2)
        row.addWidget(btn_add)
        return card

    def _build_tabs(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.addTab(self._build_list_tab("pending"), "Pendientes")
        tabs.addTab(self._build_list_tab("overdue"), "Vencidos")
        tabs.addTab(self._build_list_tab("soon"), "Por vencer")
        tabs.addTab(self._build_list_tab("paid"), "Pagados")
        tabs.currentChanged.connect(lambda _: self.refresh())
        self.tabs = tabs
        return tabs

    def _build_list_tab(self, key: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, SPACE[3], 0, 0)

        vacio = {
            "pending": ("Nadie te debe nada", "Los fiados y créditos aparecen aquí."),
            "overdue": ("Nadie está atrasado", "Todos los créditos van al corriente."),
            "soon": ("Nada vence pronto", "Aquí verás lo que toca cobrar esta semana."),
            "paid": ("Todavía no hay liquidados", "Los créditos pagados quedan aquí."),
        }[key]

        tabla = TableWithEmptyState(
            ["CLIENTE", "QUÉ SE LLEVÓ", "PLAZO", "TOTAL", "ABONADO", "DEBE", "ESTADO"],
            empty_icon="📒",
            empty_title=vacio[0],
            empty_hint=vacio[1],
            stretch_column=1,
            numeric_columns=(3, 4, 5),
        )
        tabla.table.cellDoubleClicked.connect(lambda *_: self.show_detail())
        layout.addWidget(tabla)

        if key != "paid":
            actions = QHBoxLayout()
            actions.addStretch()
            btn_detail = SecondaryButton("Ver detalle", "🔍")
            btn_detail.clicked.connect(self.show_detail)
            btn_payment = PrimaryButton("Registrar abono", "💵")
            btn_payment.clicked.connect(self.register_payment)
            btn_paid = PrimaryButton("Marcar pagado", "✅", variant="success")
            btn_paid.clicked.connect(self.mark_paid)
            for button in (btn_detail, btn_payment, btn_paid):
                actions.addWidget(button)
            layout.addLayout(actions)

        setattr(self, f"tbl_{key}", tabla)
        return widget

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        self._render_metrics()
        self._render_table("pending", loans_service.list_pending())
        self._render_table("overdue", loans_service.list_overdue())
        self._render_table("soon", loans_service.list_due_soon())
        self._render_table("paid", loans_service.list_paid())

    def _render_metrics(self) -> None:
        resumen = loans_service.summary()
        self.metrics.set_widgets(
            [
                KPICard(
                    "Te deben", fmt_money(resumen.total_pending), "📒", ACCENT_500,
                    f"{resumen.active_count} créditos",
                ),
                KPICard(
                    "Vencido", fmt_money(resumen.overdue_amount), "⚠️",
                    DANGER if resumen.overdue_count else SUCCESS,
                    f"{resumen.overdue_count} atrasados",
                ),
                KPICard(
                    "Vence esta semana", str(resumen.due_soon_count), "📅", WARNING,
                    "recuérdales antes",
                ),
                KPICard("A plazos", str(resumen.fixed_term_count), "🗓", ACCENT_500),
            ]
        )

    def _render_table(self, key: str, rows: list[LoanRow]) -> None:
        tabla = getattr(self, f"tbl_{key}")
        setattr(self, f"_rows_{key}", rows)
        tabla.set_row_count(len(rows))

        for row, prestamo in enumerate(rows):
            if prestamo.is_paid:
                estado, color = "PAGADO", SUCCESS
            elif prestamo.is_overdue:
                estado = f"VENCIDO {prestamo.days_overdue}D"
                color = DANGER
            elif prestamo.next_due_date is not None:
                estado = f"VENCE {prestamo.next_due_date:%d/%m}"
                color = WARNING
            else:
                estado = f"{prestamo.days_old}D"
                color = _age_color(prestamo.days_old)

            tabla.setItem(row, 0, cell(prestamo.customer_name, bold=True))
            tabla.setItem(row, 1, cell(prestamo.item_description or prestamo.notes))
            tabla.setItem(
                row, 2, cell(prestamo.progress_label or prestamo.term_label)
            )
            tabla.setItem(row, 3, money_cell(prestamo.amount))
            tabla.setItem(row, 4, money_cell(prestamo.amount_paid))
            tabla.setItem(
                row, 5, money_cell(prestamo.pending, color=DANGER, bold=True)
            )
            tabla.setItem(row, 6, cell(estado, color=color, align=ALIGN_RIGHT))

    def _selected(self) -> LoanRow | None:
        key = ("pending", "overdue", "soon", "paid")[self.tabs.currentIndex()]
        rows = getattr(self, f"_rows_{key}", [])
        tabla = getattr(self, f"tbl_{key}")
        index = tabla.selected_row()
        if index is None or index >= len(rows):
            warn(self, "Selecciona un crédito", "Haz clic en la fila primero.")
            return None
        return rows[index]

    def _notify(self) -> None:
        self.refresh()
        if self.on_change is not None:
            self.on_change()

    # ── Acciones ─────────────────────────────────────────────────────────

    def new_credit(self) -> None:
        dialog = CreditDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._notify()

    def show_detail(self) -> None:
        prestamo = self._selected()
        if prestamo is not None:
            ScheduleDialog(prestamo.id, self).exec()

    def register_payment(self) -> None:
        prestamo = self._selected()
        if prestamo is None:
            return
        dialog = AbonoDialog(prestamo, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            loans_service.register_payment(prestamo.id, dialog.amount, dialog.notes)
        except LoanError as exc:
            warn(self, "No se pudo abonar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error registrando abono")
            error(self, "Error", str(exc))
            return
        self._notify()

    def mark_paid(self) -> None:
        prestamo = self._selected()
        if prestamo is None:
            return
        if not confirm(
            self,
            "Marcar pagado",
            f"¿{prestamo.customer_name} liquidó los {fmt_money(prestamo.pending)} "
            "que faltaban?",
        ):
            return
        try:
            loans_service.mark_paid(prestamo.id)
        except LoanError as exc:
            warn(self, "No se pudo liquidar", str(exc))
            return
        self._notify()

    def _add_loan(self) -> None:
        try:
            loans_service.create_loan(
                self.inp_name.text(),
                self.inp_amount.value(),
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
        self._notify()


def _age_color(days: int) -> str:
    if days >= DANGER_DAYS:
        return DANGER
    if days >= WARN_DAYS:
        return WARNING
    return SUCCESS
