"""Devolver mercancía de un ticket.

Se abre desde *Ventas del día* con el ticket seleccionado. La lista trae lo que
se llevó el cliente y **cuánto queda por devolver** de cada renglón (si ya
devolvió una pieza, sólo se pueden regresar las otras). Se escribe la cantidad
en la columna *DEVOLVER*, o se usa *Devolver todo*.

Abajo, en grande, cuánto hay que regresarle: es el número que el cajero saca
del cajón.
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtWidgets import QCheckBox, QDialog, QDoubleSpinBox, QHBoxLayout, QVBoxLayout

from zyra.config.theme import DANGER, SPACE, WARNING
from zyra.core.formatting import fmt_datetime, fmt_money, fmt_qty
from zyra.core.money import sum_pesos
from zyra.data.models.returns import REFUND_DAMAGED, REFUND_EXPIRED, REFUND_REASON_LABELS
from zyra.data.models.sales import PAYMENT_CREDIT
from zyra.services import returns_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.returns_service import ReturnError, SaleForReturn
from zyra.ui.helpers import ALIGN_RIGHT, cell, centered, error, label, money_cell
from zyra.ui.widgets import (
    Card,
    FormInput,
    PrimaryButton,
    SecondaryButton,
    StyledCombo,
    StyledTable,
)

COL_PRODUCT, COL_SOLD, COL_LEFT, COL_PRICE, COL_QTY = range(5)


class RefundDialog(QDialog):
    def __init__(self, sale_id: int, parent=None):
        super().__init__(parent)
        self.sale: SaleForReturn = returns_service.sale_for_return(sale_id)
        self.refund = None
        self.setWindowTitle(f"Devolución — ticket #{sale_id}")
        # Sin alto mínimo fijo: a 543 px de alto la ventana debe caber. La lista de
        # renglones tiene su propio desplazamiento.
        self.setMinimumWidth(720)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[3])

        layout.addWidget(label(f"Devolución del ticket #{sale_id}", role="title"))
        detalle = [fmt_datetime(self.sale.date), f"total {fmt_money(self.sale.total)}"]
        if self.sale.customer_name:
            detalle.append(self.sale.customer_name)
        if self.sale.refunded_total:
            detalle.append(f"ya devuelto {fmt_money(self.sale.refunded_total)}")
        layout.addWidget(label(" · ".join(detalle), role="subtitle"))

        if self.sale.is_stale:
            aviso = label(
                f"Este ticket es de hace {self.sale.days_old} días. Revise la venta antes de devolver.",
                role="caption",
            )
            aviso.setStyleSheet(f"color:{WARNING};")
            layout.addWidget(aviso)

        self.table = StyledTable(
            ["PRODUCTO", "SE LLEVÓ", "QUEDAN", "PRECIO", "DEVOLVER"],
            stretch_column=COL_PRODUCT,
            numeric_columns=(COL_SOLD, COL_LEFT, COL_PRICE),
        )
        self.table.fix_column_width(COL_QTY, 140)
        self.table.set_touch_mode(True)
        self.table.setMinimumHeight(150)
        self.spins: dict[int, QDoubleSpinBox] = {}
        self._fill_table()
        card = Card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)

        # Motivo de lista + nota opcional en la misma fila: a 543 px de alto no sobra un renglón.
        reason_row = QHBoxLayout()
        self.cmb_reason = StyledCombo()
        for code, text in REFUND_REASON_LABELS.items():
            self.cmb_reason.addItem(text, code)
        self.cmb_reason.setAccessibleName("Motivo de la devolución")
        self.cmb_reason.currentIndexChanged.connect(self._on_reason)
        self.inp_reason = FormInput("Nota (opcional)")
        reason_row.addWidget(self.cmb_reason)
        reason_row.addWidget(self.inp_reason, 1)
        layout.addLayout(reason_row)

        self.chk_restock = QCheckBox("La mercancía vuelve al inventario")
        self.chk_restock.setChecked(True)
        self.chk_restock.setToolTip("Desmárquelo si la mercancía llegó dañada o caducada")
        layout.addWidget(self.chk_restock)

        # Tarjeta compacta, no una KPICard: en un diálogo de 600 px de alto,
        # 130 px para un solo número dejaban la tabla en dos renglones.
        self.card_total = Card(hero=True)
        total_row = QHBoxLayout(self.card_total)
        total_row.setContentsMargins(SPACE[5], SPACE[3], SPACE[5], SPACE[3])
        titulo = label("Hay que devolverle")
        titulo.setStyleSheet("color:#C9CCD3; font-size:13px;")
        self.lbl_total = label(fmt_money(0))
        self.lbl_total.setStyleSheet("color:#FFFFFF; font-size:26px; font-weight:600;")
        total_row.addWidget(titulo)
        total_row.addStretch()
        total_row.addWidget(self.lbl_total)
        layout.addWidget(self.card_total)

        if self.sale.method == PAYMENT_CREDIT:
            nota = label("Era un fiado: en vez de dar dinero, se le baja lo que debe.", role="caption")
            nota.setWordWrap(True)
            layout.addWidget(nota)

        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_all = SecondaryButton("Devolver todo", "actualizar")
        self.btn_all.clicked.connect(self._select_all)
        self.btn_ok = PrimaryButton("Registrar devolución", "confirmar")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addStretch()
        buttons.addWidget(self.btn_all)
        buttons.addWidget(self.btn_ok)
        layout.addLayout(buttons)

        self._update_total()

    # ── Construcción ─────────────────────────────────────────────────────

    def _fill_table(self) -> None:
        lineas = self.sale.lines
        self.table.setRowCount(len(lineas))
        for row, linea in enumerate(lineas):
            self.table.setItem(row, COL_PRODUCT, cell(linea.name))
            self.table.setItem(row, COL_SOLD, cell(fmt_qty(linea.quantity), align=ALIGN_RIGHT))
            queda = linea.available
            self.table.setItem(
                row,
                COL_LEFT,
                cell(fmt_qty(queda), color=None if queda else DANGER, align=ALIGN_RIGHT,
                     tooltip="Ya se devolvió todo" if not queda else ""),
            )
            self.table.setItem(row, COL_PRICE, money_cell(linea.unit_price))

            spin = QDoubleSpinBox()
            spin.setDecimals(3 if linea.quantity % 1 else 0)
            spin.setRange(0, max(0.0, queda))
            spin.setSingleStep(1)
            spin.setEnabled(queda > 0)
            spin.setAccessibleName(f"Cantidad a devolver de {linea.name}")
            spin.setProperty("compact", "true")
            spin.valueChanged.connect(lambda _v: self._update_total())
            self.spins[linea.sale_item_id] = spin
            self.table.setCellWidget(row, COL_QTY, centered(spin))

    # ── Estado ───────────────────────────────────────────────────────────

    def _on_reason(self) -> None:
        # Lo dañado o caducado no se vuelve a vender: se sugiere no regresarlo al inventario (se puede cambiar).
        self.chk_restock.setChecked(self.cmb_reason.currentData() not in (REFUND_DAMAGED, REFUND_EXPIRED))

    def _quantities(self) -> dict[int, float]:
        return {item_id: spin.value() for item_id, spin in self.spins.items() if spin.value() > 0}

    def _total(self) -> float:
        lineas = {linea.sale_item_id: linea for linea in self.sale.lines}
        return sum_pesos(*(lineas[i].amount_for(q) for i, q in self._quantities().items()))

    def _select_all(self) -> None:
        for linea in self.sale.lines:
            self.spins[linea.sale_item_id].setValue(linea.available)

    def _update_total(self) -> None:
        total = self._total()
        self.lbl_total.setText(fmt_money(total))
        self.btn_ok.setEnabled(total > 0)

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save(self) -> None:
        try:
            self.refund = returns_service.register_refund(
                self.sale.sale_id,
                self._quantities(),
                reason=self.inp_reason.text(),
                restock=self.chk_restock.isChecked(),
                reason_code=self.cmb_reason.currentData(),
            )
        except (ReturnError, PermissionDenied) as exc:
            error(self, "No se pudo devolver", str(exc))
            return
        except Exception as exc:
            logger.exception("Error registrando la devolución")
            error(self, "Error", str(exc))
            return
        self.accept()


def can_refund(sale: SaleForReturn) -> tuple[bool, str]:
    """Si se puede devolver algo de esa venta, y por qué no."""
    if sale.fully_refunded:
        return False, "De este ticket ya se devolvió todo."
    return True, ""
