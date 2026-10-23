"""Gastos: registrar, ver en qué se va el dinero y comparar contra el mes pasado.

## Lo que se corrigió

- El botón **Registrar** salía transparente, como deshabilitado: recibía un
  color donde iba la variante.
- El total del mes iba **en rojo como título**: se leía como un error de la app.
  Ahora es una tarjeta, y el rojo queda sólo para lo que de verdad es malo
  (que el gasto suba contra el mes pasado).
- No se podía ver un mes anterior ni borrar un gasto mal capturado. Borrar
  ahora exige permiso y queda en la bitácora.
"""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from zyra.config.theme import INK, SPACE
from zyra.core.formatting import MONTHS_ES, fmt_date_short, fmt_money
from zyra.services import expenses_service
from zyra.services.expenses_service import ExpenseError, ExpenseRow
from zyra.ui.helpers import cell as table_cell
from zyra.ui.helpers import centered, clear_layout, confirm, error, label, money_cell, warn
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Badge,
    Card,
    IconButton,
    KPICard,
    MoneyInput,
    PrimaryButton,
    SectionCard,
    ShareRow,
    StyledCombo,
    TableWithEmptyState,
    UpperLineEdit,
)


class ExpensesView(BaseView):
    cache_by_revision = True  # solo depende de los datos: si nada cambió desde la última vez, no se recalcula
    title = "Gastos"
    subtitle = "En qué se va el dinero del negocio"

    def __init__(self, parent=None):
        super().__init__(parent)
        today = _dt.date.today()
        self._month = _dt.date(today.year, today.month, 1)
        self._rows: list[ExpenseRow] = []

        layout = self.build_root()
        header = self.build_header(layout)

        self.btn_prev = IconButton("flecha_izquierda", "Mes anterior", variant="secondary", size=40)
        self.btn_prev.clicked.connect(lambda: self._shift_month(-1))
        self.lbl_month = label("", role="section")
        self.lbl_month.setMinimumWidth(150)
        self.btn_next = IconButton("flecha_derecha", "Mes siguiente", variant="secondary", size=40)
        self.btn_next.clicked.connect(lambda: self._shift_month(1))
        for widget in (self.btn_prev, self.lbl_month, self.btn_next):
            header.addWidget(widget)

        layout.addWidget(self._build_form())

        self.metrics = ResponsiveGrid(min_item_width=220)
        layout.addWidget(self.metrics)

        body = QHBoxLayout()
        body.setSpacing(SPACE[4])

        self.table = TableWithEmptyState(
            ["FECHA", "DESCRIPCIÓN", "CATEGORÍA", "MONTO", ""],
            empty_icon="gastos",
            empty_title="Sin gastos este mes",
            empty_hint="Registre la renta, la luz y demás pagos para ver en qué se destina el dinero.",
            stretch_column=1,
            numeric_columns=(3,),
        )
        # La insignia de categoría no cuenta para "ajustar al contenido": sin
        # ancho fijo salía cortada ("ervicios").
        for column, width in ((0, 84), (3, 110), (4, 56)):
            self.table.table.fix_column_width(column, width)
        self.table.table.fix_column_width(2, 130)  # se ajusta en _render_table
        self.table.table.set_touch_mode(True)
        table_card = Card()
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
        table_layout.addWidget(self.table)
        # La tabla lleva la descripción y la categoría: con 3 a 1 la descripción tiene su ancho.
        body.addWidget(table_card, 3)

        self.breakdown = SectionCard("Por categoría", "Del total del mes", "etiqueta")
        # Las filas de categoría van en su propia lista con desplazamiento: en una
        # ventana baja se recorren, no se aprietan (la cifra y la barra se encimaban).
        host = QWidget()
        self.breakdown_layout = QVBoxLayout(host)
        self.breakdown_layout.setContentsMargins(0, 0, 0, 0)
        self.breakdown_layout.setSpacing(SPACE[3])
        self.breakdown_scroll = QScrollArea()
        self.breakdown_scroll.setFrameShape(QFrame.NoFrame)
        self.breakdown_scroll.setWidgetResizable(True)
        self.breakdown_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.breakdown_scroll.setMinimumHeight(120)
        self.breakdown_scroll.setWidget(host)
        self.breakdown.content_layout().addWidget(self.breakdown_scroll, 1)
        self.breakdown.setMinimumWidth(220)
        body.addWidget(self.breakdown, 1)

        layout.addLayout(body, 1)

    def _build_form(self) -> Card:
        card = Card()
        row = QHBoxLayout(card)
        row.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        row.setSpacing(SPACE[3])

        self.inp_description = UpperLineEdit("¿En qué se gastó? Ej: LUZ DEL LOCAL")
        self.inp_amount = MoneyInput(placeholder="0.00")
        self.inp_amount.setMaximumWidth(160)
        self.cmb_category = StyledCombo(list(expenses_service.categories()), min_width=170)

        btn_add = PrimaryButton("Registrar gasto", "agregar")
        btn_add.clicked.connect(self._add)
        self.inp_description.returnPressed.connect(self._add)
        self.inp_amount.returnPressed.connect(self._add)

        column = QVBoxLayout()
        column.setSpacing(2)
        column.addWidget(label("NUEVO GASTO", role="overline"))
        fields = QHBoxLayout()
        fields.setSpacing(SPACE[3])
        fields.addWidget(self.inp_description, 3)
        fields.addWidget(self.inp_amount, 1)
        fields.addWidget(self.cmb_category, 1)
        fields.addWidget(btn_add)
        column.addLayout(fields)
        row.addLayout(column, 1)
        return card

    # ── Datos ────────────────────────────────────────────────────────────

    def _shift_month(self, delta: int) -> None:
        month = self._month.month - 1 + delta
        year = self._month.year + month // 12
        self._month = _dt.date(year, month % 12 + 1, 1)
        self.refresh()

    def refresh(self) -> None:
        today = _dt.date.today()
        is_current = (self._month.year, self._month.month) == (today.year, today.month)
        self.lbl_month.setText(f"{MONTHS_ES[self._month.month - 1].capitalize()} {self._month.year}")
        self.btn_next.setEnabled(not is_current)

        resumen = expenses_service.month_summary(self._month)
        self._rows = expenses_service.list_expenses(year=self._month.year, month=self._month.month)

        self._render_metrics(resumen)
        self._render_table()
        self._render_breakdown(resumen)

    def _render_metrics(self, resumen) -> None:
        cards = [
            KPICard(
                "Gastado en el mes",
                fmt_money(resumen.total),
                "gastos",
                trend=resumen.change_pct,
                inverse_trend=True,  # que el gasto suba es malo
                subtitle="vs. el mes pasado" if resumen.change_pct is not None else f"{resumen.count} gastos",
                hero=True,
            ),
            KPICard("Mes pasado", fmt_money(resumen.previous_total), "calendario", subtitle="para comparar"),
            KPICard(
                "Lo que más pesa",
                resumen.biggest_category or "—",
                "etiqueta",
                subtitle=(
                    f"{resumen.by_category[0].share_pct:.0f}% del total" if resumen.by_category else "sin gastos"
                ),
            ),
        ]
        self.metrics.set_widgets(cards)

    def _render_table(self) -> None:
        tabla = self.table.table
        self.table.set_row_count(len(self._rows))
        ancho_categoria = 0
        for row, gasto in enumerate(self._rows):
            tabla.setItem(row, 0, table_cell(fmt_date_short(gasto.date), tooltip=f"{gasto.date:%d/%m/%Y %H:%M}"))
            tabla.setItem(row, 1, table_cell(gasto.description, bold=True))
            insignia = Badge(gasto.category, "neutral")
            insignia.ensurePolished()
            ancho_categoria = max(ancho_categoria, insignia.sizeHint().width())
            tabla.setCellWidget(row, 2, centered(insignia, align_left=True))
            tabla.setItem(row, 3, money_cell(gasto.amount, color=INK, bold=True))
            borrar = IconButton("borrar", f"Borrar gasto: {gasto.description}", variant="danger-soft", size=32)
            borrar.clicked.connect(lambda _c=False, g=gasto: self._delete(g))
            tabla.setCellWidget(row, 4, centered(borrar))
        # La categoría se ajusta a la más larga que se ve, con la letra de cada sistema.
        # Un ancho fijo siempre quedaba corto para alguna categoría ("Mantenimiento").
        # Relleno de la celda (24) y del envoltorio centrado (12): el margen de 32 se quedaba corto.
        tabla.fix_column_width(2, max(130, ancho_categoria + 48))

    def _render_breakdown(self, resumen) -> None:
        clear_layout(self.breakdown_layout)
        if not resumen.by_category:
            self.breakdown_layout.addWidget(label("Todavía no hay gastos este mes.", role="caption"))
            return
        for index, categoria in enumerate(resumen.by_category):
            self.breakdown_layout.addWidget(
                ShareRow(categoria.category, fmt_money(categoria.total), categoria.share_pct,
                         "dark" if index == 0 else "neutral")
            )

    # ── Acciones ─────────────────────────────────────────────────────────

    def _add(self) -> None:
        amount = self.inp_amount.value()
        try:
            expenses_service.add_expense(self.inp_description.text(), amount, self.cmb_category.currentText())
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
        today = _dt.date.today()
        self._month = _dt.date(today.year, today.month, 1)
        self.refresh()

    def _delete(self, gasto: ExpenseRow) -> None:
        if not confirm(
            self,
            "Borrar gasto",
            f"¿Borrar {gasto.description} por {fmt_money(gasto.amount)}?\n\n"
            "Queda registrado en la bitácora quién lo borró.",
            dangerous=True,
        ):
            return
        try:
            expenses_service.delete_expense(gasto.id)
        except ExpenseError as exc:
            warn(self, "No se pudo borrar", str(exc))
            return
        self.refresh()
