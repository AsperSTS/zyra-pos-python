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

La pantalla **no tiene scroll**: el rango, las cifras y la gráfica siempre
están a la vista, y el resto se reparte en pestañas.
"""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QDateEdit,
    QFileDialog,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, NEUTRAL_500, SPACE, SUCCESS, Breakpoint
from zyra.core.formatting import (
    DAYS_SHORT_ES,
    fmt_date_short,
    fmt_money,
    fmt_money_short,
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
from zyra.ui.pdf_export import PdfExportController
from zyra.ui.responsive import FlowRow, ResponsiveGrid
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
#: Etiquetas cortas para que el rango, las fechas y la agrupación quepan en un
#: renglón. La etiqueta larga va en el tooltip.
SHORT_PRESET_LABELS = {
    "hoy": "Hoy",
    "7d": "7 días",
    "30d": "30 días",
    "mes": "Mes",
    "mes_pasado": "Mes ant.",
    "anio": "Año",
}
SHORT_GROUP_LABELS = {"dia": "Día", "semana": "Semana", "mes": "Mes"}
GROUP_TITLES = {"dia": "Ventas por día", "semana": "Ventas por semana", "mes": "Ventas por mes"}
DETAIL_TITLES = {"dia": "Detalle por día", "semana": "Detalle por semana", "mes": "Detalle por mes"}
#: Renglones visibles del detalle antes de que la tabla use su propio scroll.
DETAIL_VISIBLE_ROWS = 12


class ReportsView(BaseView):
    cache_by_revision = True  # solo depende de los datos: si nada cambió desde la última vez, no se recalcula
    title = "Reportes"
    subtitle = "Ventas, utilidad y gastos entre dos fechas"
    required_permission = "ver_reportes"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._report: SalesReport | None = None
        self._loading = False

        # Con selector: una hoja sin selector se hereda a todos los hijos.
        self.setObjectName("ReportsContent")
        self.setStyleSheet("QWidget#ReportsContent { background: transparent; }")
        layout = QVBoxLayout(self)
        padding = self.breakpoint.content_padding
        layout.setContentsMargins(padding, SPACE[4], padding, padding)
        layout.setSpacing(SPACE[3])
        self._root = layout

        header = self.build_header(layout)
        self.btn_export = SecondaryButton("Exportar ventas", "exportar")
        self.btn_export.setToolTip("Guardar cada venta del rango en un archivo para Excel")
        self.btn_export.clicked.connect(self._export)
        header.addWidget(self.btn_export)
        self._pdf_export = PdfExportController(self)
        self.btn_pdf = SecondaryButton("PDF", "exportar")
        self.btn_pdf.setEnabled(False)
        self.btn_pdf.setAccessibleName("Guardar reporte del negocio en PDF")
        self.btn_pdf.clicked.connect(self._save_pdf)
        header.addWidget(self.btn_pdf)

        layout.addWidget(self._build_filters())

        # Las seis cifras tienen su pestaña: dos filas sobre la gráfica
        # quitaban el espacio necesario para leerla en monitores pequeños.
        self.metrics = ResponsiveGrid(min_item_width=230)

        self.chart_card = SectionCard("Ventas por día", "", "reportes")
        self.lbl_best = label("", role="caption")
        self.chart_card.header_layout().addWidget(self.lbl_best)
        self.canvas = MplCanvas(10, 2.6)
        self.canvas.setMinimumHeight(110)
        self.chart_card.content_layout().addWidget(self.canvas)

        self.detail_card = SectionCard("Detalle por día", "", "calendario")
        self.tbl_detail = StyledTable(
            ["PERÍODO", "TICKETS", "VENTAS", "DEVUELTO", "COSTO", "UTILIDAD", "MARGEN"],
            stretch_column=0,
            numeric_columns=(1, 2, 3, 4, 5, 6),
        )
        self.detail_card.content_layout().addWidget(self.tbl_detail)

        self.tabs = QTabWidget()
        self.tabs.addTab(_page(self.metrics), "Resumen")
        self.tabs.addTab(_page(self.chart_card), "Gráfica")
        self.tabs.addTab(_page(self._build_breakdowns()), "Productos y pagos")
        self.tabs.addTab(_page(self.detail_card), "Detalle")
        layout.addWidget(self.tabs, 1)

        self._apply_preset(PRESET_30_DAYS, refresh=False)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_filters(self) -> Card:
        """Rango, fechas y agrupación en **un** renglón que salta de línea sólo
        si no cabe.

        Antes eran dos renglones fijos: en un monitor de 720 px de alto se
        comían el espacio de la gráfica y la segunda fila de tarjetas quedaba
        recortada. Con etiquetas cortas cabe en uno desde 1280 px.
        """
        card = Card(elevated=False)
        column = QVBoxLayout(card)
        column.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[3])

        row = FlowRow()
        self.presets = SegmentedControl(
            [(key, SHORT_PRESET_LABELS[key]) for key in PRESET_LABELS] + [(PRESET_CUSTOM, "Otro")],
            PRESET_30_DAYS,
        )
        for key, button in self.presets._buttons.items():
            button.setToolTip(PRESET_LABELS.get(key, "Elija las fechas manualmente"))
        self.presets.changed.connect(self._on_preset)
        row.add(self.presets)

        self.date_from = _date_edit()
        self.date_to = _date_edit()
        self.date_from.setToolTip("Desde")
        self.date_to.setToolTip("Hasta")
        for widget in (self.date_from, self.date_to):
            widget.dateChanged.connect(self._on_dates_edited)
        fechas = QWidget()
        fechas_layout = QHBoxLayout(fechas)
        fechas_layout.setContentsMargins(0, 0, 0, 0)
        fechas_layout.setSpacing(SPACE[1])
        fechas_layout.addWidget(self.date_from)
        fechas_layout.addWidget(label("a", role="caption"))
        fechas_layout.addWidget(self.date_to)
        row.add(fechas)

        self.groups = SegmentedControl(
            [(key, SHORT_GROUP_LABELS[key]) for key in GROUP_LABELS], GROUP_DAY
        )
        for key, button in self.groups._buttons.items():
            button.setToolTip(f"Agrupar {GROUP_LABELS[key].lower()}")
        self.groups.changed.connect(lambda _key: self.refresh())
        row.add(self.groups)

        column.addWidget(row)
        return card

    def _build_breakdowns(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.top_card = SectionCard("Lo más vendido", "Por ingresos en el rango", "estrella")
        self.tbl_top = StyledTable(
            ["PRODUCTO", "PIEZAS", "VENTAS", "UTILIDAD"], stretch_column=0, numeric_columns=(1, 2, 3)
        )
        self.tbl_top.setMinimumHeight(96)
        self.top_card.content_layout().addWidget(self.tbl_top)
        self.empty_top = EmptyState("estrella", "Sin ventas en este rango", "Pruebe con un rango más amplio.")
        self.top_card.content_layout().addWidget(self.empty_top)
        row.addWidget(self.top_card, 5)

        self.payments_card = SectionCard("Formas de pago", "Ventas netas · método original", "billetera")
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
        self.btn_pdf.setEnabled(False)
        try:
            preset = self.presets.current()
            if preset != PRESET_CUSTOM and (start, end) != reports_service.range_for(preset):
                self._apply_preset(preset, refresh=False)
                start, end = self._range()
            report = reports_service.build(start, end, self.groups.current(), preset=preset)
        except Exception:
            logger.exception("Error generando el reporte")
            self._report = None
            return
        self._report = report
        self._render_metrics(report)
        self._render_chart(report)
        self._render_top(report)
        self._render_payments(report)
        self._render_detail(report)
        self.btn_pdf.setEnabled(True)

    def _render_metrics(self, report: SalesReport) -> None:
        # Corto a propósito: en una tarjeta de 200 px, "vs 20 jul – 18 ago" se
        # cortaba a la mitad. Las fechas exactas van en el tooltip.
        comparacion = report.window.comparison_label if report.window is not None else (
            f"vs. {report.days} días" if report.days > 1 else "vs. ayer")

        def subtitle(metric, fallback: str) -> str:
            return comparacion if metric.change_pct is not None else fallback

        tarjetas = [
                KPICard(
                    "Ventas netas",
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
                    tone="danger" if report.profit.value < 0 else "success",
                    trend=report.profit.change_pct,
                    subtitle=f"margen {fmt_percent(report.margin_pct)}" if report.margin_pct is not None else "sin base para margen",
                ),
                KPICard(
                    "Tickets",
                    fmt_qty(report.tickets.value),
                    "ticket",
                    trend=report.tickets.change_pct,
                    subtitle=f"promedio {fmt_money_short(report.avg_ticket.value)}",
                ),
                KPICard(
                    "Gastos",
                    fmt_money(report.expenses),
                    "salida",
                    tone="warning" if report.expenses else "neutral",
                    subtitle="registrados en Gastos",
                ),
                KPICard(
                    "Utilidad neta",
                    fmt_money(report.net),
                    "billetera",
                    accent=DANGER if report.net < 0 else "",
                    tone="danger" if report.net < 0 else "success",
                    subtitle="utilidad menos gastos",
                ),
        ]
        if report.refunds:
            # Sólo cuando hubo: una tarjeta en cero es ruido.
            tarjetas.insert(
                1,
                KPICard(
                    "Devoluciones",
                    fmt_money(report.refunds),
                    "flecha_izquierda",
                    tone="danger",
                    accent=DANGER,
                    subtitle=f"de {fmt_money(report.gross_revenue)} cobrados",
                ),
            )
        self.metrics.set_widgets(tarjetas)

    def _render_chart(self, report: SalesReport) -> None:
        if self.chart_card.title_label is not None:
            self.chart_card.title_label.setText(GROUP_TITLES.get(report.group, "Ventas"))
        mejor = report.best_row
        self.lbl_best.setText(
            f"Mejor {_group_noun(report.group)}: {mejor.label} · {fmt_money(mejor.net_revenue)}" if mejor else ""
        )
        draw_bars(
            self.canvas,
            [row.label for row in report.rows],
            [row.net_revenue for row in report.rows],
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
            vacio = not fila.tickets and not fila.refunded
            gris = NEUTRAL_500 if vacio else None
            tabla.setItem(row, 0, cell(_row_label(fila, report.group), color=gris))
            tabla.setItem(row, 1, cell(fmt_qty(fila.tickets), color=gris, align=ALIGN_RIGHT))
            tabla.setItem(row, 2, money_cell(fila.net_revenue, color=gris, bold=not vacio))
            tabla.setItem(
                row, 3, money_cell(fila.refunded, color=gris or (DANGER if fila.refunded else NEUTRAL_500))
            )
            tabla.setItem(row, 4, money_cell(fila.cost, color=gris))
            tabla.setItem(row, 5, money_cell(fila.profit, color=gris or (DANGER if fila.profit < 0 else SUCCESS), bold=not vacio))
            tabla.setItem(row, 6, cell("—" if fila.margin_pct is None else fmt_percent(fila.margin_pct), color=gris, align=ALIGN_RIGHT))


    # ── Acciones ─────────────────────────────────────────────────────────

    def _save_pdf(self) -> None:
        if self._report is not None:
            self._pdf_export.save(self._report.window, self._report.group)

    def on_leave(self) -> None:
        self._pdf_export.cancel()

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
        self._root.setContentsMargins(padding, SPACE[4], padding, padding)


def _date_edit() -> QDateEdit:
    widget = QDateEdit()
    widget.setCalendarPopup(True)
    widget.setDisplayFormat("dd/MM/yyyy")
    widget.setMinimumWidth(138)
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


def _page(widget_or_layout) -> QWidget:
    """Envuelve una tarjeta o un layout para usarlo como pestaña."""
    page = QWidget()
    wrapper = QVBoxLayout(page)
    wrapper.setContentsMargins(0, SPACE[3], 0, 0)
    if isinstance(widget_or_layout, QWidget):
        wrapper.addWidget(widget_or_layout)
    else:
        wrapper.addLayout(widget_or_layout)
    return page
