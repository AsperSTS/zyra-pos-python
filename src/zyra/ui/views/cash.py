"""Pantalla de caja: turno actual, movimientos e historial de cortes."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QTabWidget, QVBoxLayout, QWidget

from zyra.config.shortcuts import (
    ACTION_CASH_CUT,
    ACTION_CASH_IN,
    ACTION_CASH_OUT,
    key_for,
)
from zyra.config.theme import DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money
from zyra.data.models.cash import CASH_IN, CASH_OUT
from zyra.services import auth_service, cash_service
from zyra.ui.dialogs import CashMovementDialog, CloseRegisterDialog, OpenRegisterDialog
from zyra.ui.helpers import ALIGN_RIGHT, cell, label, money_cell
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Card,
    KPICard,
    PrimaryButton,
    SecondaryButton,
    TableWithEmptyState,
)


class CashView(BaseView):
    cache_by_revision = True  # solo depende de los datos: si nada cambió desde la última vez, no se recalcula
    title = "Caja"
    subtitle = "Turno actual y cortes anteriores"

    def __init__(self, on_change=None, parent=None):
        super().__init__(parent)
        self.on_change = on_change

        layout = self.build_root()
        header = self.build_header(layout)

        self.btn_open = PrimaryButton("Abrir caja", "candado_abierto")
        self.btn_open.clicked.connect(self.open_register)
        self.btn_in = SecondaryButton(f"Entrada ({key_for(ACTION_CASH_IN)})", "entrada")
        self.btn_in.clicked.connect(lambda: self.register_movement(CASH_IN))
        self.btn_out = SecondaryButton(f"Salida ({key_for(ACTION_CASH_OUT)})", "salida")
        self.btn_out.clicked.connect(lambda: self.register_movement(CASH_OUT))
        self.btn_close = PrimaryButton(
            f"Hacer corte ({key_for(ACTION_CASH_CUT)})", "calculadora", variant="dark"
        )
        self.btn_close.clicked.connect(self.close_register)

        for button in (self.btn_open, self.btn_in, self.btn_out, self.btn_close):
            header.addWidget(button)

        self.metrics = ResponsiveGrid(min_item_width=150)
        layout.addWidget(self.metrics)

        self.movements = TableWithEmptyState(
            ["HORA", "MOVIMIENTO", "MOTIVO", "QUIÉN", "MONTO"],
            empty_icon="efectivo",
            empty_title="Sin movimientos de efectivo",
            empty_hint="Aquí aparecen los retiros e ingresos que no son ventas.",
            stretch_column=2,
            numeric_columns=(4,),
        )
        movement_card = Card()
        movement_layout = QVBoxLayout(movement_card)
        movement_layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        movement_layout.addWidget(label("Movimientos del turno", role="section"))
        movement_layout.addWidget(self.movements)

        self.history = TableWithEmptyState(
            ["ABIERTA", "CERRADA", "QUIÉN", "ESPERADO", "CONTADO", "DIFERENCIA"],
            empty_icon="ticket",
            empty_title="Todavía no hay cortes",
            empty_hint="El primer corte aparece aquí cuando cierres la caja.",
            stretch_column=2,
            numeric_columns=(3, 4, 5),
        )
        history_card = Card()
        history_layout = QVBoxLayout(history_card)
        history_layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        history_layout.addWidget(label("Cortes anteriores", role="section"))
        history_layout.addWidget(self.history)
        self.history_card = history_card

        # En pestañas: las dos tablas juntas no caben en un monitor de 768 px
        # de alto y el corte del día quedaba fuera de la pantalla.
        self.tabs = QTabWidget()
        self.tabs.addTab(_page(movement_card), "Turno actual")
        self.tabs.addTab(_page(history_card), "Cortes anteriores")
        layout.addWidget(self.tabs, 1)

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        session = cash_service.current_session()
        self._render_metrics(session)
        self._render_movements(session)
        self._render_history()
        self._update_buttons(session)
        self._update_tabs()

    def _update_tabs(self) -> None:
        """La pestaña de cortes sólo para quien puede verlos."""
        puede = auth_service.can("ver_cortes")
        self.tabs.setTabVisible(1, puede)

    def _update_buttons(self, session) -> None:
        abierta = session is not None
        self.btn_open.setVisible(not abierta)
        self.btn_close.setVisible(abierta)
        self.btn_in.setVisible(abierta and auth_service.can("movimiento_caja"))
        self.btn_out.setVisible(abierta and auth_service.can("movimiento_caja"))


    def _render_metrics(self, session) -> None:
        if session is None:
            self.metrics.set_widgets(
                [
                    KPICard(
                        "Estado de la caja",
                        "Cerrada",
                        "candado",
                        accent=DANGER,
                        subtitle="Ábrala con el fondo inicial para poder vender",
                        tone="danger",
                    )
                ]
            )
            return

        # El esperado no se enseña aquí: contarlo con el número a la vista
        # convierte el corte en un trámite. Ver CloseRegisterDialog.
        cards = [
            KPICard(
                "Ventas en efectivo",
                fmt_money(session.cash_sales),
                "efectivo",
                subtitle=f"{session.ticket_count} tickets · abierta por {session.opened_by_name.title()}",
                hero=True,
            ),
            KPICard("Fondo inicial", fmt_money(session.opening_amount), "moneda",
                    subtitle=f"desde las {session.opened_at:%H:%M}"),
            KPICard("Tarjeta", fmt_money(session.card_sales), "tarjeta", subtitle="no entra al cajón"),
            KPICard("Entradas", fmt_money(session.cash_in), "entrada", tone="success"),
            KPICard("Salidas", fmt_money(session.cash_out), "salida", tone="warning"),
        ]
        self.metrics.set_widgets(cards)

    def _render_movements(self, session) -> None:
        movimientos = session.movements if session else []
        self.movements.set_row_count(len(movimientos))
        for row, mov in enumerate(movimientos):
            self.movements.setItem(row, 0, cell(f"{mov.date:%H:%M}"))
            self.movements.setItem(row, 1, cell(mov.move_label))
            self.movements.setItem(row, 2, cell(mov.reason))
            self.movements.setItem(row, 3, cell(mov.user_name))
            self.movements.setItem(
                row,
                4,
                money_cell(
                    mov.signed_amount,
                    color=SUCCESS if mov.signed_amount > 0 else DANGER,
                    bold=True,
                ),
            )

    def _render_history(self) -> None:
        if not auth_service.can("ver_cortes"):
            self.history.set_row_count(0)
            return

        cortes = [c for c in cash_service.session_history(limit=60) if not c.is_open]
        self.history.set_row_count(len(cortes))
        for row, corte in enumerate(cortes):
            diferencia = corte.difference
            color = (
                SUCCESS
                if abs(diferencia) < 0.01
                else (DANGER if diferencia < 0 else WARNING)
            )
            self.history.setItem(row, 0, cell(f"{corte.opened_at:%d/%m %H:%M}"))
            self.history.setItem(
                row,
                1,
                cell(f"{corte.closed_at:%d/%m %H:%M}" if corte.closed_at else "—"),
            )
            self.history.setItem(row, 2, cell(corte.closed_by_name or "—"))
            self.history.setItem(row, 3, money_cell(corte.expected_amount or 0.0))
            self.history.setItem(
                row, 4, cell("Sin conteo", align=ALIGN_RIGHT) if corte.uncounted else money_cell(corte.counted_amount or 0.0)
            )
            self.history.setItem(
                row,
                5,
                cell(
                    "—" if corte.uncounted else f"{diferencia:+,.2f}".replace(",", " "),
                    color=None if corte.uncounted else color,
                    bold=True,
                    align=ALIGN_RIGHT,
                ),
            )

    # ── Acciones ─────────────────────────────────────────────────────────

    def open_register(self) -> bool:
        """Abre la caja. Devuelve True si quedó abierta."""
        dialog = OpenRegisterDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        self.refresh()
        self._notify()
        return True

    def register_movement(self, move_type: str = CASH_OUT) -> None:
        dialog = CashMovementDialog(move_type, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()
            self._notify()

    def close_register(self) -> None:
        dialog = CloseRegisterDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.refresh()
        self._notify()

        corte = dialog.result_session
        if corte is None:
            return
        from zyra.ui.helpers import inform

        diferencia = corte.difference
        detalle = (
            "Turno cerrado sin contar el cajón."
            if corte.uncounted
            else "La caja cuadró exacto."
            if abs(diferencia) < 0.01
            else (
                f"Faltaron {fmt_money(abs(diferencia))}."
                if diferencia < 0
                else f"Sobraron {fmt_money(diferencia)}."
            )
        )
        inform(
            self,
            "Corte realizado",
            f"{detalle}\n\n"
            f"Esperado: {fmt_money(corte.expected_amount or 0)}\n"
            f"Contado:  {'sin conteo' if corte.uncounted else fmt_money(corte.counted_amount or 0)}\n"
            f"Tickets:  {corte.ticket_count}",
        )

    def _notify(self) -> None:
        if self.on_change is not None:
            self.on_change()


def _page(card) -> QWidget:
    """Una tarjeta como pestaña, con un respiro arriba."""
    page = QWidget()
    wrapper = QVBoxLayout(page)
    wrapper.setContentsMargins(0, SPACE[3], 0, 0)
    wrapper.addWidget(card)
    return page
