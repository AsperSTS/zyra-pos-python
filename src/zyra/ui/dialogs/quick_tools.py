"""Herramientas rápidas del POS: ventas del día (F9) y calculadora de cambio (Ctrl+K).

Antes, estas dos teclas decían "Todavía no disponible".
"""

from __future__ import annotations

import datetime as _dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QVBoxLayout

from zyra.config.theme import INK, SPACE
from zyra.core.formatting import fmt_date_long, fmt_money, fmt_qty
from zyra.services import auth_service, returns_service, sales_service
from zyra.services.dashboard_service import PAYMENT_LABELS
from zyra.services.returns_service import ReturnError
from zyra.ui.helpers import ALIGN_RIGHT, cell, inform, label, money_cell, warn
from zyra.ui.widgets import (
    Card,
    ChipButton,
    KPICard,
    MoneyInput,
    SecondaryButton,
    StyledTable,
    TableWithEmptyState,
)


class DaySalesDialog(QDialog):
    """F9: qué se ha vendido hoy, ticket por ticket.

    Para contestar "¿ya me cobraste?" o "¿cuánto llevamos?" sin salir de la
    caja. Al elegir un ticket se ven sus renglones.
    """

    def __init__(self, parent=None, day: _dt.date | None = None):
        super().__init__(parent)
        self.setWindowTitle("Ventas del día")
        self.setMinimumSize(900, 420)
        self.resize(900, 500)
        self._sales = sales_service.sales_for_day(day)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Ventas del día", role="title"))
        layout.addWidget(label(fmt_date_long(day).capitalize(), role="subtitle"))

        total = sum(s.total for s in self._sales)
        by_method: dict[str, float] = {}
        for sale in self._sales:
            by_method[sale.method] = by_method.get(sale.method, 0.0) + sale.total

        cards = QHBoxLayout()
        cards.setSpacing(SPACE[3])
        cards.addWidget(KPICard("Vendido", fmt_money(total), "cobrar", subtitle=f"{len(self._sales)} tickets", hero=True))
        for method, amount in sorted(by_method.items(), key=lambda kv: -kv[1]):
            cards.addWidget(KPICard(PAYMENT_LABELS.get(method, method.title()), fmt_money(amount), _method_icon(method)))
        layout.addLayout(cards)

        body = QHBoxLayout()
        body.setSpacing(SPACE[4])

        self.tbl_sales = TableWithEmptyState(
            ["HORA", "TICKET", "PIEZAS", "PAGO", "CAJERO", "TOTAL"],
            empty_icon="ticket",
            empty_title="Todavía no hay ventas hoy",
            empty_hint="Las ventas que cobres aparecerán aquí.",
            stretch_column=3,
            numeric_columns=(2, 5),
        )
        self.tbl_sales.set_row_count(len(self._sales))
        # Cajero y cantidad pasan al detalle del ticket; la lista conserva
        # hora, folio, pago y total sin columnas de apenas unos píxeles.
        self.tbl_sales.table.setColumnHidden(2, True)
        self.tbl_sales.table.setColumnHidden(4, True)
        for row, sale in enumerate(self._sales):
            table = self.tbl_sales.table
            table.setItem(row, 0, cell(f"{sale.date:%H:%M}"))
            table.setItem(row, 1, cell(f"#{sale.id}", bold=True))
            table.setItem(row, 2, cell(fmt_qty(sale.item_count), align=ALIGN_RIGHT))
            table.setItem(row, 3, cell(PAYMENT_LABELS.get(sale.method, sale.method.title())))
            table.setItem(row, 4, cell(sale.user_name.title()))
            table.setItem(row, 5, money_cell(sale.total, color=INK, bold=True))
        self.tbl_sales.table.currentCellChanged.connect(lambda r, *_: self._show_lines(r))
        # En tarjeta, como el detalle de al lado: suelta sobre el fondo gris se
        # veía como un recorte sin borde.
        sales_card = Card(elevated=False)
        sales_layout = QVBoxLayout(sales_card)
        sales_layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
        sales_layout.addWidget(self.tbl_sales)
        body.addWidget(sales_card, 3)

        detail = Card(elevated=False)
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        self.lbl_detail = label("Elija un ticket para ver qué se llevó", role="section")
        self.lbl_detail.setWordWrap(True)
        detail_layout.addWidget(self.lbl_detail)
        self.lbl_cashier = label("", role="caption")
        detail_layout.addWidget(self.lbl_cashier)
        self.tbl_lines = StyledTable(["PRODUCTO", "CANT", "SUBTOTAL"], stretch_column=0, numeric_columns=(1, 2))
        detail_layout.addWidget(self.tbl_lines)
        body.addWidget(detail, 2)
        layout.addLayout(body, 1)

        close = SecondaryButton("Cerrar")
        close.clicked.connect(self.accept)
        self.btn_refund = SecondaryButton("Devolver…", "flecha_izquierda")
        self.btn_refund.setToolTip("Regresar mercancía de este ticket y devolver el dinero")
        self.btn_refund.clicked.connect(self._refund)
        buttons = QHBoxLayout()
        buttons.addStretch()
        # Devolver es del administrador: el cajero no saca dinero del cajón.
        self.btn_refund.setVisible(auth_service.can("cancelar_venta"))
        buttons.addWidget(self.btn_refund)
        buttons.addWidget(close)
        layout.addLayout(buttons)

        if self._sales:
            self.tbl_sales.table.selectRow(0)
            self._show_lines(0)

    def _selected_sale(self):
        row = self.tbl_sales.selected_row()
        return self._sales[row] if row is not None and row < len(self._sales) else None

    def _refund(self) -> None:
        from zyra.ui.dialogs.refund import RefundDialog, can_refund

        venta = self._selected_sale()
        if venta is None:
            inform(self, "Elija un ticket", "Haga clic en la venta que se va a devolver.")
            return
        try:
            puede, motivo = can_refund(returns_service.sale_for_return(venta.id))
        except ReturnError as exc:
            warn(self, "No se pudo abrir", str(exc))
            return
        if not puede:
            inform(self, "Nada que devolver", motivo)
            return
        dialogo = RefundDialog(venta.id, self)
        if dialogo.exec() == QDialog.DialogCode.Accepted and dialogo.refund is not None:
            inform(
                self,
                "Devolución registrada",
                f"Se devolvieron {fmt_money(dialogo.refund.total)} del ticket #{venta.id}.",
            )
            self.accept()

    def _show_lines(self, row: int) -> None:
        if not (0 <= row < len(self._sales)):
            return
        sale = self._sales[row]
        self.lbl_detail.setText(f"Ticket #{sale.id} · {sale.date:%H:%M} · {fmt_money(sale.total)}")
        self.lbl_cashier.setText(f"Atendió {sale.user_name.title()} · {fmt_qty(sale.item_count)} artículos")
        self.tbl_lines.setRowCount(len(sale.lines))
        for index, line in enumerate(sale.lines):
            self.tbl_lines.setItem(index, 0, cell(line.name))
            self.tbl_lines.setItem(index, 1, cell(fmt_qty(line.quantity), align=ALIGN_RIGHT))
            self.tbl_lines.setItem(index, 2, money_cell(line.subtotal))


class ChangeCalculatorDialog(QDialog):
    """Ctrl+K: calcular el cambio sin tocar el ticket.

    Para cuando el cliente cambia de opinión sobre con qué billete paga, o para
    una cuenta rápida fuera de una venta.
    """

    def __init__(self, total: float = 0.0, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Calculadora de cambio")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Calculadora de cambio", role="title"))

        layout.addWidget(label("TOTAL", role="overline"))
        self.inp_total = MoneyInput(total if total else None)
        self.inp_total.textChanged.connect(self._rebuild_quick)
        self.inp_total.textChanged.connect(self._recalculate)
        layout.addWidget(self.inp_total)

        layout.addWidget(label("EL CLIENTE PAGA CON", role="overline"))
        self.inp_paid = MoneyInput()
        self.inp_paid.textChanged.connect(self._recalculate)
        layout.addWidget(self.inp_paid)

        self.quick = QGridLayout()
        self.quick.setSpacing(SPACE[2])
        layout.addLayout(self.quick)

        self.result = Card(elevated=False, hero=True)
        result_layout = QHBoxLayout(self.result)
        result_layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        self.lbl_caption = label("Cambio")
        self.lbl_caption.setStyleSheet("color:#C9CCD3; font-size:15px;")
        self.lbl_change = label(fmt_money(0))
        self.lbl_change.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.lbl_change.setStyleSheet("color:#FFFFFF; font-size:34px; font-weight:600;")
        result_layout.addWidget(self.lbl_caption)
        result_layout.addStretch()
        result_layout.addWidget(self.lbl_change)
        layout.addWidget(self.result)

        close = SecondaryButton("Cerrar")
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(close)
        layout.addLayout(buttons)

        self._rebuild_quick()
        self._recalculate()
        (self.inp_paid if total else self.inp_total).setFocus()

    def _rebuild_quick(self) -> None:
        """Montos rápidos. Sólo dependen del total, no de lo que paga."""
        total = self.inp_total.value()
        while self.quick.count():
            item = self.quick.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for index, amount in enumerate(sales_service.suggest_cash_amounts(total)[1:]):
            chip = ChipButton(fmt_money(amount).replace(".00", ""), checkable=False)
            chip.clicked.connect(lambda _c=False, a=amount: self.inp_paid.setText(f"{a:.2f}"))
            self.quick.addWidget(chip, 0, index)

    def _recalculate(self) -> None:
        total = self.inp_total.value()
        paid = self.inp_paid.value()
        change = paid - total
        if not paid:
            self.lbl_caption.setText("Cambio")
            self.lbl_change.setText(fmt_money(0))
            self.lbl_change.setStyleSheet("color:#FFFFFF; font-size:34px; font-weight:600;")
        elif change >= 0:
            self.lbl_caption.setText("Cambio")
            self.lbl_change.setText(fmt_money(change))
            self.lbl_change.setStyleSheet("color:#FFFFFF; font-size:34px; font-weight:600;")
        else:
            self.lbl_caption.setText("Faltan")
            self.lbl_change.setText(fmt_money(abs(change)))
            self.lbl_change.setStyleSheet("color:#FDBA9B; font-size:34px; font-weight:600;")


def _method_icon(method: str) -> str:
    return {"efectivo": "efectivo", "tarjeta": "tarjeta", "transferencia": "transferencia", "fiado": "fiado"}.get(
        method, "cobrar"
    )
