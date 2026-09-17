"""Reportes: ventas, utilidad y gastos entre dos fechas.

## Cómo se lee

1. **Rango en un clic.** *Hoy · 7 días · 30 días · Este mes · Mes pasado · Este
   año*. Antes había que abrir dos calendarios y apretar *Consultar* para ver
   algo tan común como "el mes pasado". Las fechas siguen ahí para un rango a
   mano, y al cambiarlas el reporte se actualiza solo.
2. **Cinco cifras.** Ventas (la tarjeta oscura), utilidad, tickets, gastos y lo
   que *quedó* después de gastos. Cada una con su flecha contra el período
   anterior de la misma duración.
3. **La gráfica sin huecos**, con el mejor día resaltado y su monto escrito.
4. **Qué se vendió y cómo pagaron**, y al final el detalle por día, semana o
   mes para quien quiere los números exactos.

Todo sale de `reports_service.build()`; la vista no arma consultas.
"""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, NEUTRAL_500, SPACE, SUCCESS, Breakpoint
from zyra.core.formatting import (
    DAYS_SHORT_ES,
    fmt_date_short,
    fmt_money,
    fmt_percent,
    fmt_qty,
)
from zyra.services import reports_service
from zyra.services.reports_service import (
    GROUP_DAY,
    GROUP_LABELS,
    PRESET_30_DAYS,
    PRESET_LABELS,
    SalesReport,
)
from zyra.ui.helpers import (
    ALIGN_RIGHT,
    cell,
    clear_layout,
    error,
    inform,
    label,
    money_cell,
)
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Card,
    EmptyState,
    KPICard,
    MplCanvas,
    SecondaryButton,
    SectionCard,
    SegmentedControl,
    ShareRow,
    StyledTable,
)
from zyra.ui.widgets.charts import draw_bars

PRESET_CUSTOM = "otro"
GROUP_TITLES = {"dia": "Ventas por día", "semana": "Ventas por semana", "mes": "Ventas por mes"}
DETAIL_TITLES = {"dia": "Detalle por día", "semana": "Detalle por semana", "mes": "Detalle por mes"}
#: Renglones visibles del detalle antes de que la tabla use su propio scroll.
DETAIL_VISIBLE_ROWS = 12


class ReportsView(BaseView):
    title = "Reportes"
    subtitle = "Ventas, utilidad y gastos entre dos fechas"
    required_permission = "ver_reportes"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._report: SalesReport | None = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        container = QWidget()
        # Con selector: una hoja sin selector se hereda a todos los hijos.
        container.setObjectName("ReportsContent")
        container.setStyleSheet("QWidget#ReportsContent { background: transparent; }")
        scroll.viewport().setObjectName("ReportsViewport")
        scroll.viewport().setStyleSheet("QWidget#ReportsViewport { background: transparent; }")
        scroll.setWidget(container)

        layout = QVBoxLayout(container)
        padding = self.breakpoint.content_padding
        layout.setContentsMargins(padding, SPACE[5], padding, padding)
        layout.setSpacing(SPACE[4])
        self._root = layout

        header = self.build_header(layout)
        self.btn_export = SecondaryButton("Exportar ventas", "exportar")
        self.btn_export.setToolTip("Guardar cada venta del rango en un archivo para Excel")
        self.btn_export.clicked.connect(self._export)
        header.addWidget(self.btn_export)

        layout.addWidget(self._build_filters())

        self.metrics = ResponsiveGrid(min_item_width=200)
        layout.addWidget(self.metrics)

        self.chart_card = SectionCard("Ventas por día", "", "reportes")
        self.lbl_best = label("", role="caption")
        self.chart_card.header_layout().addWidget(self.lbl_best)
        self.canvas = MplCanvas(10, 3)
        self.canvas.setMinimumHeight(260)
        self.chart_card.content_layout().addWidget(self.canvas)
        layout.addWidget(self.chart_card)

        layout.addLayout(self._build_breakdowns())

        self.detail_card = SectionCard("Detalle por día", "", "calendario")
        self.tbl_detail = StyledTable(
            ["PERÍODO", "TICKETS", "VENTAS", "COSTO", "UTILIDAD", "MARGEN"],
            stretch_column=0,
            numeric_columns=(1, 2, 3, 4, 5),
        )
        self.detail_card.content_layout().addWidget(self.tbl_detail)
        layout.addWidget(self.detail_card)
        layout.addStretch()

        self._apply_preset(PRESET_30_DAYS, refresh=False)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_filters(self) -> Card:
        """Dos renglones: en uno solo, a 1440 px la pantalla se desbordaba."""
        card = Card(elevated=False)
        column = QVBoxLayout(card)
        column.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])
        column.setSpacing(SPACE[3])

        top = QHBoxLayout()
        top.setSpacing(SPACE[3])
        self.presets = SegmentedControl(
            [*PRESET_LABELS.items(), (PRESET_CUSTOM, "Otro rango")], PRESET_30_DAYS
        )
        self.presets.changed.connect(self._on_preset)
        top.addWidget(self.presets)
        top.addStretch()
        column.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(SPACE[2])
        self.date_from = _date_edit()
        self.date_to = _date_edit()
        for widget in (self.date_from, self.date_to):
            widget.dateChanged.connect(self._on_dates_edited)
        bottom.addWidget(label("Del", role="caption"))
        bottom.addWidget(self.date_from)
        bottom.addWidget(label("al", role="caption"))
        bottom.addWidget(self.date_to)
        bottom.addStretch()
        bottom.addWidget(label("Agrupar", role="caption"))
        self.groups = SegmentedControl(list(GROUP_LABELS.items()), GROUP_DAY)
        self.groups.changed.connect(lambda _key: self.refresh())
        bottom.addWidget(self.groups)
        column.addLayout(bottom)
        return card

    def _build_breakdowns(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.top_card = SectionCard("Lo más vendido", "Por ingresos en el rango", "estrella")
        self.tbl_top = StyledTable(
            ["PRODUCTO", "PIEZAS", "VENTAS", "UTILIDAD"], stretch_column=0, numeric_columns=(1, 2, 3)
        )
        self.tbl_top.setMinimumHeight(250)
        self.top_card.content_layout().addWidget(self.tbl_top)
        self.empty_top = EmptyState("estrella", "Sin ventas en este rango", "Prueba con un rango más amplio.")
        self.top_card.content_layout().addWidget(self.empty_top)
        row.addWidget(self.top_card, 5)

        self.payments_card = SectionCard("Formas de pago", "Cómo te pagaron", "billetera")
        self.payments_layout = QVBoxLayout()
        self.payments_layout.setSpacing(SPACE[3])
        self.payments_card.content_layout().addLayout(self.payments_layout)
        self.payments_card.content_layout().addStretch()
        row.addWidget(self.payments_card, 3)
        return row

    # ── Rango ────────────────────────────────────────────────────────────

    def _on_preset(self, preset: str) -> None:
        if preset != PRESET_CUSTOM:
            self._apply_preset(preset)

    def _apply_preset(self, preset: str, refresh: bool = True) -> None:
        start, end = reports_service.range_for(preset)
        self._loading = True
        self.date_from.setDate(QDate(start.year, start.month, start.day))
        self.date_to.setDate(QDate(end.year, end.month, end.day))
        # Al cambiar de rango se elige la agrupación que se lee bien: un año
        # por día serían 365 barras.
        self.groups.set_current(reports_service.suggested_group(start, end))
        self._loading = False
        self.presets.set_current(preset)
        if refresh:
            self.refresh()

    def _on_dates_edited(self) -> None:
        if self._loading:
            return
        self.presets.set_current(PRESET_CUSTOM)
        self.refresh()

    def _range(self) -> tuple[_dt.date, _dt.date]:
        return self.date_from.date().toPython(), self.date_to.date().toPython()

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        if self._loading:
            return
        start, end = self._range()
        try:
            report = reports_service.build(start, end, self.groups.current())
        except Exception:
            logger.exception("Error generando el reporte")
            return
        self._report = report
        self._render_metrics(report)
        self._render_chart(report)
        self._render_top(report)
        self._render_payments(report)
        self._render_detail(report)

    def _render_metrics(self, report: SalesReport) -> None:
        comparacion = f"vs {_span(report.previous_from, report.previous_to)}"

        def subtitle(metric, fallback: str) -> str:
            return comparacion if metric.change_pct is not None else fallback

        self.metrics.set_widgets(
            [
                KPICard(
                    "Ventas",
                    fmt_money(report.revenue.value),
                    "cobrar",
                    trend=report.revenue.change_pct,
                    subtitle=subtitle(report.revenue, _span(report.date_from, report.date_to)),
                    hero=True,
                ),
                KPICard(
                    "Utilidad",
                    fmt_money(report.profit.value),
                    "sube",
                    tone="success",
                    trend=report.profit.change_pct,
                    subtitle=f"margen {fmt_percent(report.margin_pct)}",
                ),
                KPICard(
                    "Tickets",
                    fmt_qty(report.tickets.value),
                    "ticket",
                    trend=report.tickets.change_pct,
                    subtitle=f"promedio {fmt_money(report.avg_ticket.value)}",
                ),
                KPICard(
                    "Gastos",
                    fmt_money(report.expenses),
                    "salida",
                    tone="warning" if report.expenses else "neutral",
                    subtitle="registrados en Gastos",
                ),
                KPICard(
                    "Te quedó",
                    fmt_money(report.net),
                    "billetera",
                    accent=DANGER if report.net < 0 else "",
                    tone="danger" if report.net < 0 else "success",
                    subtitle="utilidad menos gastos",
                ),
            ]
        )

    def _render_chart(self, report: SalesReport) -> None:
        if self.chart_card.title_label is not None:
            self.chart_card.title_label.setText(GROUP_TITLES.get(report.group, "Ventas"))
        mejor = report.best_row
        self.lbl_best.setText(
            f"Mejor {_group_noun(report.group)}: {mejor.label} · {fmt_money(mejor.revenue)}" if mejor else ""
        )
        draw_bars(
            self.canvas,
            [row.label for row in report.rows],
            [row.revenue for row in report.rows],
            [row is mejor for row in report.rows],
        )

    def _render_top(self, report: SalesReport) -> None:
        productos = report.top_products
        self.tbl_top.setVisible(bool(productos))
        self.empty_top.setVisible(not productos)
        self.tbl_top.setRowCount(len(productos))
        for row, producto in enumerate(productos):
            self.tbl_top.setItem(row, 0, cell(producto.name, bold=row == 0))
            self.tbl_top.setItem(row, 1, cell(fmt_qty(producto.units), align=ALIGN_RIGHT))
            self.tbl_top.setItem(row, 2, money_cell(producto.revenue, bold=True))
            self.tbl_top.setItem(row, 3, money_cell(producto.profit or 0.0, color=SUCCESS))

    def _render_payments(self, report: SalesReport) -> None:
        clear_layout(self.payments_layout)
        if not report.payments:
            self.payments_layout.addWidget(label("Sin ventas en este rango.", role="caption"))
        for index, share in enumerate(report.payments):
            self.payments_layout.addWidget(
                ShareRow(share.label, fmt_money(share.total), share.share_pct, "lime" if index == 0 else "neutral")
            )

    def _render_detail(self, report: SalesReport) -> None:
        if self.detail_card.title_label is not None:
            self.detail_card.title_label.setText(DETAIL_TITLES.get(report.group, "Detalle"))

        # El más reciente arriba: es el que se busca primero.
        filas = list(reversed(report.rows))
        tabla = self.tbl_detail
        tabla.setRowCount(len(filas))
        for row, fila in enumerate(filas):
            vacio = not fila.tickets
            gris = NEUTRAL_500 if vacio else None
            tabla.setItem(row, 0, cell(_row_label(fila, report.group), color=gris))
            tabla.setItem(row, 1, cell(fmt_qty(fila.tickets), color=gris, align=ALIGN_RIGHT))
            tabla.setItem(row, 2, money_cell(fila.revenue, color=gris, bold=not vacio))
            tabla.setItem(row, 3, money_cell(fila.cost, color=gris))
            tabla.setItem(row, 4, money_cell(fila.profit, color=gris or SUCCESS, bold=not vacio))
            tabla.setItem(row, 5, cell("—" if vacio else fmt_percent(fila.margin_pct), color=gris, align=ALIGN_RIGHT))

        visibles = min(max(len(filas), 1), DETAIL_VISIBLE_ROWS)
        alto_fila = tabla.verticalHeader().defaultSectionSize()
        tabla.setFixedHeight(tabla.horizontalHeader().sizeHint().height() + visibles * alto_fila + 4)

    # ── Acciones ─────────────────────────────────────────────────────────

    def _export(self) -> None:
        start, end = self._range()
        sugerido = f"ventas_{start:%Y-%m-%d}_a_{end:%Y-%m-%d}.csv"
        path, _filter = QFileDialog.getSaveFileName(self, "Exportar ventas", sugerido, "CSV (*.csv)")
        if not path:
            return
        try:
            count = reports_service.export_sales_csv(path, start, end)
        except OSError as exc:
            error(self, "No se pudo exportar", f"No se pudo escribir el archivo.\n{exc}")
            return
        inform(self, "Listo", f"{count} ventas guardadas en:\n{path}")

    def on_breakpoint_changed(self, breakpoint: Breakpoint, previous: Breakpoint | None) -> None:
        padding = breakpoint.content_padding
        self._root.setContentsMargins(padding, SPACE[5], padding, padding)


def _date_edit() -> QDateEdit:
    widget = QDateEdit()
    widget.setCalendarPopup(True)
    widget.setDisplayFormat("dd/MM/yyyy")
    widget.setMinimumWidth(160)
    return widget


def _span(start: _dt.date, end: _dt.date) -> str:
    """`17 ago – 16 sep`, o sólo `17 sep` si es un día."""
    if start == end:
        return fmt_date_short(start)
    return f"{fmt_date_short(start)} – {fmt_date_short(end)}"


def _group_noun(group: str) -> str:
    return {"dia": "día", "semana": "semana", "mes": "mes"}.get(group, "período")


def _row_label(row, group: str) -> str:
    if group == "semana":
        return f"Semana del {_span(row.start, row.end)}"
    if group == "mes":
        return row.label.capitalize()
    return f"{DAYS_SHORT_ES[row.start.weekday()].capitalize()} {row.label}"
