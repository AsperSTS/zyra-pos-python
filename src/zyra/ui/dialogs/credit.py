"""Alta de un crédito a plazos, con la previa del calendario.

El caso: alguien se lleva un teléfono de $4 000 y va a pagar en quincenas. Lo
importante de esta pantalla es que **el cliente vea el calendario antes de
aceptar** — "8 pagos de $437.50, el primero el 25 de agosto" — porque después
no hay discusión sobre lo que se pactó.
"""

from __future__ import annotations

import datetime as _dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDateEdit,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.core.formatting import fmt_money
from zyra.data.models.loans import FREQ_BIWEEKLY
from zyra.services import loans_service
from zyra.services.loans_service import LoanError
from zyra.ui.helpers import cell, centered, error, label, money_cell, warn
from zyra.ui.widgets import (
    Badge,
    Card,
    FormInput,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    StyledCombo,
    StyledTable,
    UpperLineEdit,
)

INSTALLMENT_OPTIONS = [2, 3, 4, 6, 8, 10, 12, 15, 18, 24]


class CreditDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.created_id: int | None = None
        self.setWindowTitle("Nuevo crédito a plazos")
        self.setMinimumWidth(780)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Crédito a plazos", role="title"))
        layout.addWidget(
            label(
                "Para un artículo que se paga en abonos con fecha. "
                "Para un fiado normal use 'Anotar fiado'.",
                role="subtitle",
            )
        )

        body = QHBoxLayout()
        body.setSpacing(SPACE[5])
        body.addLayout(self._build_form(), 1)
        body.addWidget(self._build_preview(), 1)
        layout.addLayout(body)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_save = PrimaryButton("Crear crédito", "confirmar")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        self._update_preview()
        self.inp_customer.setFocus()

    def _build_form(self) -> QVBoxLayout:
        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        plan = QFormLayout()
        plan.setSpacing(SPACE[3])
        plan.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.inp_customer = UpperLineEdit("NOMBRE DEL CLIENTE")
        self.inp_phone = FormInput("Opcional")
        self.inp_phone.setToolTip("Para recordarle cuando le toque pagar")
        self.inp_item = UpperLineEdit("EJ: TELÉFONO")
        self.inp_total = MoneyInput()
        self.inp_down = MoneyInput(0.0)

        self.cmb_count = StyledCombo()
        for count in INSTALLMENT_OPTIONS:
            self.cmb_count.addItem(f"{count} pagos", count)
        self.cmb_count.setCurrentIndex(INSTALLMENT_OPTIONS.index(8))

        self.cmb_frequency = StyledCombo()
        for value, text in loans_service.frequency_options():
            self.cmb_frequency.addItem(text, value)
        index = self.cmb_frequency.findData(FREQ_BIWEEKLY)
        if index >= 0:
            self.cmb_frequency.setCurrentIndex(index)

        self.date_first = QDateEdit()
        self.date_first.setCalendarPopup(True)
        self.date_first.setDate(_dt.date.today())
        self.date_first.setDisplayFormat("dd/MM/yyyy")

        self.inp_notes = FormInput("Nota (opcional)")

        form.addRow("Cliente *:", self.inp_customer)
        form.addRow("Teléfono:", self.inp_phone)
        form.addRow("Qué se llevó:", self.inp_item)
        form.addRow("Precio total *:", self.inp_total)
        form.addRow("Enganche:", self.inp_down)
        plan.addRow("Número de pagos:", self.cmb_count)
        plan.addRow("Cada cuándo:", self.cmb_frequency)
        plan.addRow("Primer pago:", self.date_first)
        plan.addRow("Nota:", self.inp_notes)

        for widget in (self.inp_total, self.inp_down):
            widget.textChanged.connect(self._update_preview)
        self.cmb_count.currentIndexChanged.connect(self._update_preview)
        self.cmb_frequency.currentIndexChanged.connect(self._update_preview)
        self.date_first.dateChanged.connect(self._update_preview)
        self.tabs = QTabWidget()
        for title, fields in (("Cliente y artículo", form), ("Plan de pagos", plan)):
            page = QWidget()
            page_layout = QVBoxLayout(page)
            page_layout.addLayout(fields)
            page_layout.addStretch()
            self.tabs.addTab(page, title)
        column = QVBoxLayout()
        column.addWidget(self.tabs)
        return column

    def _build_preview(self) -> Card:
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        layout.setSpacing(SPACE[2])

        layout.addWidget(label("Así quedarían los pagos", role="section"))
        self.lbl_summary = label("", role="subtitle")
        self.lbl_summary.setWordWrap(True)
        layout.addWidget(self.lbl_summary)

        self.tbl_preview = StyledTable(
            ["PAGO", "VENCE", "MONTO"], stretch_column=1, numeric_columns=(2,)
        )
        # Anchos fijos para # y monto: la fecha se llevaba el resto y aun así
        # salía "23..." con la tarjeta angosta.
        self.tbl_preview.fix_column_width(0, 72)
        self.tbl_preview.fix_column_width(2, 110)
        card.setMinimumWidth(320)
        layout.addWidget(self.tbl_preview)
        return card

    # ── Previa ───────────────────────────────────────────────────────────

    def _update_preview(self) -> None:
        total = self.inp_total.value()
        down = self.inp_down.value()
        count = self.cmb_count.currentData() or 1

        calendario = loans_service.preview_schedule(
            total_amount=total,
            installment_count=count,
            frequency=self.cmb_frequency.currentData(),
            down_payment=down,
            first_due_date=self.date_first.date().toPython(),
        )

        self.tbl_preview.setRowCount(len(calendario))
        for row, pago in enumerate(calendario):
            self.tbl_preview.setItem(row, 0, cell(str(pago.number)))
            self.tbl_preview.setItem(row, 1, cell(f"{pago.due_date:%d/%m/%Y}"))
            self.tbl_preview.setItem(row, 2, money_cell(pago.amount))

        if not calendario:
            self.lbl_summary.setText("Escriba el precio para ver el calendario.")
            return

        financiado = total - down
        self.lbl_summary.setText(
            f"{len(calendario)} pagos de {fmt_money(calendario[0].amount)}\n"
            f"A crédito: {fmt_money(financiado)}"
            + (f" (enganche {fmt_money(down)})" if down else "")
            + f"\nÚltimo pago: {calendario[-1].due_date:%d/%m/%Y}"
        )
        self.lbl_summary.setStyleSheet(f"color:{SUCCESS};")

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save(self) -> None:
        if not self.inp_customer.text().strip():
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta el cliente", "Cliente que recibe el crédito")
            self.inp_customer.setFocus()
            return
        if self.inp_total.value() <= 0:
            self.tabs.setCurrentIndex(0)
            warn(self, "Falta el precio", "Escriba el precio total del artículo.")
            self.inp_total.setFocus()
            return

        try:
            self.created_id = loans_service.create_credit(
                customer_name=self.inp_customer.text(),
                total_amount=self.inp_total.value(),
                installment_count=self.cmb_count.currentData(),
                frequency=self.cmb_frequency.currentData(),
                down_payment=self.inp_down.value(),
                phone=self.inp_phone.text().strip(),
                item_description=self.inp_item.text(),
                notes=self.inp_notes.text(),
                first_due_date=self.date_first.date().toPython(),
            )
        except LoanError as exc:
            warn(self, "No se pudo crear", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error creando el crédito")
            error(self, "Error", str(exc))
            return

        self.accept()


class ScheduleDialog(QDialog):
    """El calendario de un crédito y su historial de abonos."""

    def __init__(self, loan_id: int, parent=None):
        super().__init__(parent)
        self.loan = loans_service.get_loan(loan_id)
        self.setWindowTitle("Detalle del crédito")
        self.setMinimumSize(680, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        if self.loan is None:
            layout.addWidget(label("El crédito ya no existe.", tone="danger"))
            return

        heading = label(self.loan.customer_name, role="title")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        detalle = [self.loan.term_label]
        if self.loan.item_description:
            detalle.insert(0, self.loan.item_description)
        if self.loan.phone:
            detalle.append(f"Tel. {self.loan.phone}")
        layout.addWidget(label(" · ".join(detalle), role="subtitle"))

        resumen = label(
            f"Debe {fmt_money(self.loan.pending)} de {fmt_money(self.loan.amount)}"
            + (f" · {self.loan.progress_label}" if self.loan.progress_label else "")
        )
        # Rojo si todavía debe, verde si ya liquidó: antes todo salía verde y
        # "Debe $1,200" se leía como buena noticia.
        color = SUCCESS if self.loan.pending <= 0.005 else DANGER
        resumen.setStyleSheet(f"font-size:16px; font-weight:600; color:{color};")
        layout.addWidget(resumen)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)

        if self.loan.installments:
            tabla = StyledTable(
                ["PAGO", "VENCE", "MONTO", "ABONADO", "ESTADO"],
                stretch_column=1,
                numeric_columns=(2, 3),
            )
            tabla.setRowCount(len(self.loan.installments))
            tabla.set_touch_mode(True)
            tabla.fix_column_width(4, 200)
            for row, pago in enumerate(self.loan.installments):
                if pago.is_paid:
                    estado, tono = "Pagado", "success"
                elif pago.days_overdue:
                    dias = pago.days_overdue
                    estado, tono = f"Atrasado {dias} día{'s' if dias != 1 else ''}", "danger"
                elif pago.paid_amount:
                    estado, tono = "Pagado en parte", "warning"
                else:
                    estado, tono = "Pendiente", "neutral"
                tabla.setItem(row, 0, cell(str(pago.number)))
                tabla.setItem(row, 1, cell(f"{pago.due_date:%d/%m/%Y}"))
                tabla.setItem(row, 2, money_cell(pago.amount))
                tabla.setItem(row, 3, money_cell(pago.paid_amount))
                tabla.setCellWidget(row, 4, centered(Badge(estado, tono), align_left=True))
            self.tabs.addTab(tabla, "Calendario de pagos")

        historial = loans_service.payment_history(loan_id)
        if historial:
            tabla_abonos = StyledTable(
                ["FECHA", "MONTO", "QUIÉN", "NOTA"], stretch_column=3,
                numeric_columns=(1,),
            )
            tabla_abonos.setRowCount(len(historial))
            for row, abono in enumerate(historial):
                tabla_abonos.setItem(row, 0, cell(f"{abono.date:%d/%m/%Y %H:%M}"))
                tabla_abonos.setItem(row, 1, money_cell(abono.amount))
                tabla_abonos.setItem(row, 2, cell(abono.user_name))
                tabla_abonos.setItem(row, 3, cell(abono.notes))
            self.tabs.addTab(tabla_abonos, "Abonos recibidos")
        else:
            self.tabs.addTab(label("Todavía no hay abonos registrados.", role="subtitle"), "Abonos recibidos")

        buttons = QHBoxLayout()
        buttons.addStretch()
        close = SecondaryButton("Cerrar")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)
