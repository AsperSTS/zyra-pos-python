"""Diálogos de caja: abrir, mover efectivo y hacer el corte."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.settings import get_settings
from zyra.config.theme import DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money
from zyra.data.models.cash import CASH_DROP, CASH_IN, CASH_OUT
from zyra.services import cash_service
from zyra.services.cash_service import CashError, CashSessionRow
from zyra.ui.helpers import error, label, warn
from zyra.ui.widgets import (
    Card,
    FormInput,
    MoneyInput,
    PrimaryButton,
    SecondaryButton,
    StyledTable,
)


class OpenRegisterDialog(QDialog):
    """Abrir la caja con el fondo del día."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.session: CashSessionRow | None = None
        self.setWindowTitle("Abrir caja")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Abrir caja", role="title"))
        layout.addWidget(
            label(
                "Indique el fondo inicial: el efectivo que se deja en el cajón "
                "para dar cambio.",
                role="subtitle",
            )
        )

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_amount = MoneyInput(0.0)
        self.inp_notes = FormInput("Nota (opcional)")
        form.addRow("Fondo inicial:", self.inp_amount)
        form.addRow("Nota:", self.inp_notes)
        layout.addLayout(form)

        # Sugerir lo del turno anterior ahorra teclear el mismo número a diario.
        previous = self._previous_closing()
        if previous is not None:
            hint = label(
                f"El turno anterior cerró con {fmt_money(previous)}.",
                role="caption",
            )
            layout.addWidget(hint)
            self.inp_amount.setText(f"{previous:.2f}")

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        accept = PrimaryButton("Abrir caja", "candado_abierto")
        accept.setDefault(True)
        accept.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        layout.addLayout(buttons)

        self.inp_amount.setFocus()
        self.inp_amount.selectAll()

    def _previous_closing(self) -> float | None:
        try:
            history = cash_service.session_history(limit=1)
        except Exception:
            # El cajero no tiene permiso de ver cortes: no es un error, sólo
            # no hay sugerencia.
            return None
        if not history or history[0].counted_amount is None:
            return None
        return history[0].counted_amount

    def _accept(self) -> None:
        try:
            self.session = cash_service.open_session(
                self.inp_amount.value(), self.inp_notes.text()
            )
        except CashError as exc:
            warn(self, "No se pudo abrir", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error abriendo la caja")
            error(self, "Error", str(exc))
            return
        self.accept()


class CashMovementDialog(QDialog):
    """Entrada o salida de efectivo que no es una venta."""

    def __init__(self, move_type: str = CASH_OUT, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Movimiento de efectivo")
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Movimiento de efectivo", role="title"))

        self.group = QButtonGroup(self)
        self.radio_out = QRadioButton("Sacar dinero (pago a proveedor, gasto)")
        self.radio_in = QRadioButton("Meter dinero (cambio, abono de fiado)")
        self.radio_drop = QRadioButton("Retirar a la caja fuerte")
        for index, radio in enumerate((self.radio_out, self.radio_in, self.radio_drop)):
            self.group.addButton(radio, index)
            layout.addWidget(radio)
        {CASH_OUT: self.radio_out, CASH_IN: self.radio_in, CASH_DROP: self.radio_drop}[
            move_type
        ].setChecked(True)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_amount = MoneyInput()
        self.inp_reason = FormInput("Ej: pago al repartidor de refrescos")
        form.addRow("Monto:", self.inp_amount)
        form.addRow("Motivo *:", self.inp_reason)
        layout.addLayout(form)

        layout.addWidget(
            label(
                "El motivo es obligatorio: sin él, un retiro es indistinguible "
                "de un faltante a la hora del corte.",
                role="caption",
            )
        )

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        accept = PrimaryButton("Registrar", "efectivo")
        accept.setDefault(True)
        accept.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        layout.addLayout(buttons)

        self.inp_amount.setFocus()

    def _move_type(self) -> str:
        if self.radio_in.isChecked():
            return CASH_IN
        if self.radio_drop.isChecked():
            return CASH_DROP
        return CASH_OUT

    def _accept(self) -> None:
        try:
            cash_service.register_movement(
                self.inp_amount.value(), self._move_type(), self.inp_reason.text()
            )
        except CashError as exc:
            warn(self, "No se pudo registrar", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error registrando movimiento de efectivo")
            error(self, "Error", str(exc))
            return
        self.accept()


class CloseRegisterDialog(QDialog):
    """El corte: contar el efectivo y ver si cuadra.

    **Conteo a ciegas.** Se pide primero lo contado y sólo después se revela lo
    esperado. Si el cajero ve el número antes, cuadra el conteo con la pantalla
    en vez de con el cajón y el corte deja de detectar nada. Se puede apagar
    con `settings.blind_cash_count`, que sólo tiene sentido si el dueño es
    quien cuenta.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result_session: CashSessionRow | None = None
        self.session = cash_service.current_session()
        self.blind = get_settings().blind_cash_count

        self.setWindowTitle("Corte de caja")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Corte de caja", role="title"))
        if self.session is not None:
            layout.addWidget(
                label(
                    f"Turno abierto por {self.session.opened_by_name} el "
                    f"{self.session.opened_at:%d/%m/%Y a las %H:%M}",
                    role="subtitle",
                )
            )

        self.tabs = QTabWidget()
        count_page = QWidget()
        count_layout = QVBoxLayout(count_page)
        self.tabs.addTab(count_page, "Conteo")
        self.tabs.addTab(self._build_summary(), "Desglose del turno")
        layout.addWidget(self.tabs)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_counted = MoneyInput()
        self.inp_notes = FormInput("Nota del corte (opcional)")
        form.addRow("Efectivo contado:", self.inp_counted)
        form.addRow("Nota:", self.inp_notes)
        count_layout.addLayout(form)

        self.card_result = Card()
        result_layout = QVBoxLayout(self.card_result)
        result_layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        self.lbl_result = label("", role="section")
        self.lbl_result.setWordWrap(True)
        result_layout.addWidget(self.lbl_result)
        count_layout.addWidget(self.card_result)
        count_layout.addStretch()
        self.card_result.setVisible(False)

        buttons = QHBoxLayout()
        # Quien no cuenta el cajón cierra igual: queda registrado "sin conteo", no como un faltante.
        self.btn_skip = SecondaryButton("Sin contar")
        self.btn_skip.setToolTip("Cerrar el turno sin contar el cajón; queda registrado como cierre sin conteo")
        self.btn_skip.clicked.connect(self._close_uncounted)
        buttons.addWidget(self.btn_skip)
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_accept = PrimaryButton("Ver resultado", "calculadora")
        self.btn_accept.setDefault(True)
        self.btn_accept.clicked.connect(self._on_accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_accept)
        layout.addLayout(buttons)

        self._revealed = not self.blind
        if not self.blind:
            self._show_expected()
            self.btn_accept.setText("Cerrar caja")

        self.inp_counted.setFocus()

    def _build_summary(self) -> Card:
        """Desglose del turno. **Sin el total esperado** si es conteo a ciegas."""
        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[2])

        session = self.session
        if session is None:
            layout.addWidget(label("No hay caja abierta.", tone="danger"))
            return card

        self.tbl = StyledTable(["CONCEPTO", "MONTO"], stretch_column=0)
        filas = [
            ("Fondo inicial", session.opening_amount),
            ("Ventas en efectivo", session.cash_sales),
            ("Entradas de efectivo", session.cash_in),
            ("Salidas de efectivo", -session.cash_out),
        ]
        self.tbl.setRowCount(len(filas))
        from zyra.ui.helpers import cell, money_cell

        for row, (concepto, monto) in enumerate(filas):
            self.tbl.setItem(row, 0, cell(concepto))
            self.tbl.setItem(
                row, 1, money_cell(monto, color=DANGER if monto < 0 else None)
            )
        # Los cuatro conceptos completos: con alto máximo de 160 px, "Salidas de
        # efectivo" quedaba escondida y el corte no se entendía.
        self.tbl.fit_height()
        layout.addWidget(self.tbl)

        detalle = label(
            f"{session.ticket_count} tickets · "
            f"tarjeta {fmt_money(session.card_sales)} · "
            f"fiado y transferencia {fmt_money(session.other_sales)} "
            "(no entran al cajón)",
            role="caption",
        )
        detalle.setWordWrap(True)
        layout.addWidget(detalle)
        return card

    def _show_expected(self) -> None:
        if self.session is None:
            return
        esperado = cash_service.expected_now()
        self.lbl_result.setText(f"Debería haber {fmt_money(esperado)} en el cajón.")
        self.card_result.setVisible(True)

    def _on_accept(self) -> None:
        self.tabs.setCurrentIndex(0)
        if self.session is None:
            self.reject()
            return

        if self.blind and not self._revealed:
            # Primer clic: se congela el conteo y se revela la diferencia.
            if self.inp_counted.value() <= 0 and not self.inp_counted.text().strip():
                warn(self, "Falta el conteo", "Escriba el efectivo contado.")
                return
            self._reveal()
            return

        self._close()

    def _reveal(self) -> None:
        contado = self.inp_counted.value()
        esperado = cash_service.expected_now()
        diferencia = contado - esperado

        if abs(diferencia) < 0.01:
            texto = f"Cuadra exacto: {fmt_money(contado)}."
            color = SUCCESS
        elif diferencia < 0:
            texto = (
                f"Faltan {fmt_money(abs(diferencia))}.\n"
                f"Efectivo contado: {fmt_money(contado)}; esperado: "
                f"{fmt_money(esperado)}."
            )
            color = DANGER
        else:
            texto = (
                f"Sobran {fmt_money(diferencia)}.\n"
                f"Efectivo contado: {fmt_money(contado)}; esperado: "
                f"{fmt_money(esperado)}."
            )
            color = WARNING

        self.lbl_result.setText(texto)
        self.lbl_result.setStyleSheet(f"color:{color}; font-size:15px; font-weight:600;")
        self.card_result.setVisible(True)
        # El conteo ya no se puede cambiar: si se pudiera, ver la diferencia y
        # "corregir" el número sería trivial.
        self.inp_counted.setReadOnly(True)
        self._revealed = True
        self.btn_accept.setText("Cerrar caja")

    def _close_uncounted(self) -> None:
        if self.session is None:
            self.reject()
            return
        self._close(counted=False)

    def _close(self, counted: bool = True) -> None:
        try:
            self.result_session = cash_service.close_session(
                self.inp_counted.value() if counted else None, self.inp_notes.text()
            )
        except CashError as exc:
            warn(self, "No se pudo cerrar", str(exc))
            return
        except Exception as exc:
            from loguru import logger

            logger.exception("Error cerrando la caja")
            error(self, "Error", str(exc))
            return
        self.accept()
