"""Créditos: fiados sueltos y pagos a plazos, con seguimiento."""

from __future__ import annotations

from loguru import logger
from PySide6.QtWidgets import QDialog, QHBoxLayout, QTabWidget, QVBoxLayout, QWidget

from zyra.config.theme import DANGER, SPACE
from zyra.core.formatting import fmt_date_short, fmt_money
from zyra.core.text import search_key
from zyra.services import auth_service, loans_service
from zyra.services.loans_service import LoanError, LoanRow
from zyra.ui.dialogs import AbonoDialog, CreditDialog, ScheduleDialog
from zyra.ui.helpers import cell, centered, confirm, error, label, money_cell, warn
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Badge,
    Card,
    FormInput,
    KPICard,
    MoneyInput,
    PrimaryButton,
    SearchLineEdit,
    SecondaryButton,
    TableWithEmptyState,
    UpperLineEdit,
)

WARN_DAYS = 7
DANGER_DAYS = 14
TAB_TITLES = {"pending": "Pendientes", "overdue": "Vencidos", "soon": "Por vencer", "paid": "Pagados"}


class LoansView(BaseView):
    cache_by_revision = True  # solo depende de los datos: si nada cambió desde la última vez, no se recalcula
    title = "Créditos"
    subtitle = "Fiados y pagos a plazos"

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self.on_change = on_change
        self._current: list[LoanRow] = []

        layout = self.build_root()
        header = self.build_header(layout)

        # Con 30 fiados abiertos, buscar a "DOÑA MARY" leyendo la tabla es más
        # lento que preguntarle a ella. Va en el encabezado: en la esquina de
        # las pestañas medía 38 px de alto y el campo (40) salía recortado.
        self.txt_search = SearchLineEdit("Buscar cliente o artículo…")
        self.txt_search.setFixedWidth(260)
        self.txt_search.textChanged.connect(lambda _t: self._apply_filter())
        header.addWidget(self.txt_search)

        self.btn_credit = PrimaryButton("Crédito a plazos", "calendario", variant="dark")
        self.btn_credit.setToolTip("Un artículo que se paga en abonos con fecha")
        self.btn_credit.clicked.connect(self.new_credit)
        header.addWidget(self.btn_credit)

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

        self.inp_name = UpperLineEdit("Cliente")
        self.inp_name.setAccessibleName("Nombre del cliente")
        self.inp_phone = FormInput("Teléfono")
        self.inp_phone.setMaximumWidth(150)
        self.inp_amount = MoneyInput()
        self.inp_amount.setMaximumWidth(140)
        self.inp_notes = FormInput("Qué se llevó")

        btn_add = PrimaryButton("Anotar fiado", "agregar")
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
        for key, title in TAB_TITLES.items():
            tabs.addTab(self._build_list_tab(key), title)
        # Cambiar de pestaña ya no vuelve a consultar todo: las cuatro listas
        # se cargan juntas en `refresh()`.
        self.tabs = tabs
        return tabs

    def _build_list_tab(self, key: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, SPACE[3], 0, 0)

        vacio = {
            "pending": ("Sin saldos pendientes", "Los fiados y créditos aparecen aquí."),
            "overdue": ("Nadie está atrasado", "Todos los créditos van al corriente."),
            "soon": ("Nada vence pronto", "Aquí aparecen los cobros que vencen esta semana."),
            "paid": ("Todavía no hay liquidados", "Los créditos pagados quedan aquí."),
        }[key]

        tabla = TableWithEmptyState(
            ["CLIENTE", "QUÉ SE LLEVÓ", "PLAZO", "TOTAL", "ABONADO", "DEBE", "ESTADO"],
            empty_icon="creditos",
            empty_title=vacio[0],
            empty_hint=vacio[1],
            stretch_column=1,
            numeric_columns=(3, 4, 5),
        )
        for column, width in ((0, 210), (2, 140), (3, 110), (4, 110), (5, 110), (6, 190)):
            tabla.table.fix_column_width(column, width)
        tabla.table.set_touch_mode(True)
        tabla.table.cellDoubleClicked.connect(lambda *_: self.show_detail())
        layout.addWidget(tabla)

        if key != "paid":
            actions = QHBoxLayout()
            actions.addStretch()
            btn_detail = SecondaryButton("Ver detalle", "ver")
            btn_detail.clicked.connect(self.show_detail)
            btn_payment = PrimaryButton("Registrar abono", "efectivo")
            btn_payment.clicked.connect(self.register_payment)
            btn_paid = PrimaryButton("Marcar pagado", "confirmar", variant="dark")
            btn_paid.clicked.connect(self.mark_paid)
            for button in (btn_detail, btn_payment, btn_paid):
                actions.addWidget(button)
            layout.addLayout(actions)

        setattr(self, f"tbl_{key}", tabla)
        return widget

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        # Un cajero anota fiados pero no crea créditos a plazos: el botón le
        # llevaba a un formulario que al final le negaba el permiso.
        self.btn_credit.setVisible(auth_service.can("crear_credito"))
        self._render_metrics()
        listas = {
            "pending": loans_service.list_pending(),
            "overdue": loans_service.list_overdue(),
            "soon": loans_service.list_due_soon(),
            "paid": loans_service.list_paid(),
        }
        self._all = listas
        for index, (key, rows) in enumerate(listas.items()):
            self._render_table(key, self._filtered(rows))
            # El conteo en la pestaña dice si vale la pena abrirla.
            nombre = TAB_TITLES[key]
            self.tabs.setTabText(index, f"{nombre} · {len(rows)}" if rows and key != "paid" else nombre)

    def _render_metrics(self) -> None:
        resumen = loans_service.summary()
        self.metrics.set_widgets(
            [
                KPICard(
                    "Por cobrar",
                    fmt_money(resumen.total_pending),
                    "creditos",
                    subtitle=f"{resumen.active_count} créditos activos",
                    hero=True,
                ),
                KPICard(
                    "Vencido",
                    fmt_money(resumen.overdue_amount),
                    "alerta",
                    accent=DANGER if resumen.overdue_count else "",
                    subtitle=f"{resumen.overdue_count} con pagos atrasados",
                    tone="danger" if resumen.overdue_count else "success",
                ),
                KPICard(
                    "Vence esta semana",
                    str(resumen.due_soon_count),
                    "calendario",
                    subtitle="recuérdales antes",
                    tone="warning" if resumen.due_soon_count else "neutral",
                ),
                KPICard("A plazos", str(resumen.fixed_term_count), "reloj", subtitle="con calendario de pagos"),
            ]
        )

    def _filtered(self, rows: list[LoanRow]) -> list[LoanRow]:
        termino = search_key(self.txt_search.text().strip()) if hasattr(self, "txt_search") else ""
        if not termino:
            return rows
        return [
            r
            for r in rows
            if termino in search_key(f"{r.customer_name} {r.item_description} {r.notes}")
        ]

    def _apply_filter(self) -> None:
        for key, rows in getattr(self, "_all", {}).items():
            self._render_table(key, self._filtered(rows))

    def _render_table(self, key: str, rows: list[LoanRow]) -> None:
        tabla = getattr(self, f"tbl_{key}")
        setattr(self, f"_rows_{key}", rows)
        tabla.set_row_count(len(rows))

        for row, prestamo in enumerate(rows):
            estado, tono = loan_status(prestamo)

            tabla.setItem(row, 0, cell(prestamo.customer_name, bold=True, tooltip=prestamo.customer_name))
            description = prestamo.item_description or prestamo.notes
            tabla.setItem(row, 1, cell(description, tooltip=description))
            tabla.setItem(
                row, 2, cell(prestamo.progress_label or prestamo.term_label)
            )
            tabla.setItem(row, 3, money_cell(prestamo.amount))
            tabla.setItem(row, 4, money_cell(prestamo.amount_paid))
            tabla.setItem(
                row, 5, money_cell(prestamo.pending, color=DANGER, bold=True)
            )
            tabla.setCellWidget(row, 6, centered(Badge(estado, tono), align_left=True))
        self._update_columns()

    def _update_columns(self) -> None:
        for key in TAB_TITLES:
            table = getattr(self, f"tbl_{key}").table
            for column in (2, 4):
                table.setColumnHidden(column, self.width() < 1180)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "tabs"):
            self._update_columns()

    def _selected(self) -> LoanRow | None:
        key = ("pending", "overdue", "soon", "paid")[self.tabs.currentIndex()]
        rows = getattr(self, f"_rows_{key}", [])
        tabla = getattr(self, f"tbl_{key}")
        index = tabla.selected_row()
        if index is None or index >= len(rows):
            warn(self, "Seleccione un crédito", "Haga clic en la fila primero.")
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
        except Exception as exc:
            logger.exception("Error liquidando crédito")
            error(self, "No se pudo liquidar", str(exc))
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


def _days(n: int) -> str:
    return "1 día" if n == 1 else f"{n} días"


def loan_status(prestamo: LoanRow) -> tuple[str, str]:
    """Texto y tono de la insignia de estado.

    Antes decía `VENCIDO 20D` o `45D`: abreviaturas que había que descifrar.
    """
    if prestamo.is_paid:
        return "Pagado", "success"
    if prestamo.is_overdue:
        return f"Atrasado {_days(prestamo.days_overdue)}", "danger"
    if prestamo.next_due_date is not None:
        return f"Vence: {fmt_date_short(prestamo.next_due_date)}", "warning"
    dias = prestamo.days_old
    tono = "danger" if dias >= DANGER_DAYS else "warning" if dias >= WARN_DAYS else "neutral"
    return ("Fiado hoy" if dias == 0 else f"Fiado hace {_days(dias)}"), tono
