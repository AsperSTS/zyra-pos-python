"""Reportes por rango de fechas."""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from zyra.config.theme import (
    COLOR_ACCENT,
    COLOR_BORDER,
    COLOR_PRIMARY,
    COLOR_PURPLE,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    COLOR_WARNING,
    COLOR_WHITE,
)
from zyra.core.formatting import fmt_money
from zyra.services import reports_service
from zyra.services.reports_service import (
    GROUP_DAY,
    GROUP_MONTH,
    GROUP_WEEK,
    PeriodReport,
)
from zyra.ui.helpers import cell, clear_layout, error, inform, shadow
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    MplCanvas,
    PrimaryButton,
    SecondaryButton,
    SectionCard,
    StyledCombo,
    StyledTable,
)
from zyra.ui.widgets.charts import style_axes

DEFAULT_RANGE_DAYS = 30


class ReportsView(BaseView):
    title = "Reportes"

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)

        header = self.build_header(layout)
        btn_export = SecondaryButton("Exportar CSV", "📤")
        btn_export.clicked.connect(self._export)
        header.addWidget(btn_export)

        layout.addWidget(self._build_filters())

        self.kpi_row = QHBoxLayout()
        self.kpi_row.setSpacing(10)
        layout.addLayout(self.kpi_row)

        chart_card = SectionCard("Ingresos por Período")
        self.canvas = MplCanvas(10, 3.5)
        chart_card.content_layout().addWidget(self.canvas)
        layout.addWidget(chart_card)

        detail_card = SectionCard("Detalle de Ventas")
        self.table = StyledTable(
            ["FECHA", "TICKETS", "INGRESOS", "COSTO", "UTILIDAD"], stretch_column=0
        )
        detail_card.content_layout().addWidget(self.table)
        layout.addWidget(detail_card)

        self.refresh()

    def _build_filters(self) -> QFrame:
        card = QFrame()
        card.setStyleSheet(
            f"""
            QFrame {{
                background:{COLOR_WHITE}; border-radius:10px;
                border:1px solid {COLOR_BORDER};
            }}
            QLabel {{
                background:transparent; border:none;
                color:{COLOR_TEXT_MUTED}; font-size:12px;
            }}
            """
        )
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(12)

        self.date_from = _date_edit(QDate.currentDate().addDays(-DEFAULT_RANGE_DAYS))
        self.date_to = _date_edit(QDate.currentDate())

        self.cmb_group = StyledCombo([GROUP_DAY, GROUP_WEEK, GROUP_MONTH], min_width=120)
        self.cmb_group.setMinimumHeight(36)

        btn_apply = PrimaryButton("Consultar", "🔍")
        btn_apply.setFixedHeight(38)
        btn_apply.clicked.connect(self.refresh)

        row.addWidget(QLabel("Desde:"))
        row.addWidget(self.date_from)
        row.addWidget(QLabel("Hasta:"))
        row.addWidget(self.date_to)
        row.addWidget(QLabel("Agrupar:"))
        row.addWidget(self.cmb_group)
        row.addWidget(btn_apply)
        row.addStretch()
        return card

    # ── Datos ────────────────────────────────────────────────────────────

    def _range(self) -> tuple[_dt.datetime, _dt.datetime]:
        start = self.date_from.date().toPython()
        end = self.date_to.date().toPython()
        if start > end:
            start, end = end, start
        return (
            _dt.datetime.combine(start, _dt.time.min),
            _dt.datetime.combine(end, _dt.time.max),
        )

    def refresh(self) -> None:
        date_from, date_to = self._range()
        try:
            report = reports_service.period_report(
                date_from, date_to, self.cmb_group.currentText()
            )
        except Exception as exc:
            logger.exception(f"Error generando el reporte: {exc}")
            return

        self._render_kpis(report)
        self._render_chart(report)
        self._render_table(report)

    def _render_kpis(self, report: PeriodReport) -> None:
        clear_layout(self.kpi_row)
        if report.is_empty:
            empty = QLabel("Sin ventas en el período seleccionado.")
            empty.setStyleSheet(f"color:{COLOR_TEXT_MUTED}; font-size:13px;")
            self.kpi_row.addWidget(empty)
            self.kpi_row.addStretch()
            return

        metrics = [
            ("Ingresos Totales", fmt_money(report.total_revenue), COLOR_ACCENT),
            ("Utilidad Bruta", fmt_money(report.total_profit), COLOR_SUCCESS),
            ("Margen Promedio", f"{report.margin_pct:.1f}%", COLOR_PRIMARY),
            ("Tickets", str(report.ticket_count), COLOR_WARNING),
            ("Ticket Promedio", fmt_money(report.avg_ticket), COLOR_PURPLE),
        ]
        for title, value, color in metrics:
            self.kpi_row.addWidget(_metric_card(title, value, color))

    def _render_chart(self, report: PeriodReport) -> None:
        if report.is_empty:
            self.canvas.render_empty("Sin ventas en el período")
            return

        frame = report.frame
        positions = range(len(frame))
        width = 0.35

        ax = self.canvas.reset()
        ax.bar(
            [i - width / 2 for i in positions],
            frame["ingresos"],
            width,
            label="Ingresos",
            color=COLOR_ACCENT,
            alpha=0.9,
        )
        ax.bar(
            [i + width / 2 for i in positions],
            frame["utilidad"],
            width,
            label="Utilidad",
            color=COLOR_SUCCESS,
            alpha=0.9,
        )
        ax.set_xticks(list(positions))
        ax.set_xticklabels(frame["period"], rotation=45, fontsize=8)
        style_axes(ax)
        ax.legend(fontsize=9, frameon=False)
        self.canvas.fig.tight_layout()
        self.canvas.draw()

    def _render_table(self, report: PeriodReport) -> None:
        frame = report.frame
        self.table.setRowCount(len(frame))
        for row, (_index, record) in enumerate(frame.iterrows()):
            self.table.setItem(row, 0, cell(str(record["period"])))
            self.table.setItem(row, 1, cell(str(int(record["tickets"]))))
            self.table.setItem(row, 2, cell(fmt_money(record["ingresos"])))
            self.table.setItem(row, 3, cell(fmt_money(record["costo"])))
            self.table.setItem(
                row, 4, cell(fmt_money(record["utilidad"]), color=COLOR_SUCCESS, bold=True)
            )

    def _export(self) -> None:
        date_from, date_to = self._range()
        default_name = (
            f"reporte_{date_from:%Y-%m-%d}_{date_to:%Y-%m-%d}.csv"
        )
        path, _filter = QFileDialog.getSaveFileName(
            self, "Exportar Reporte", default_name, "CSV (*.csv)"
        )
        if not path:
            return
        try:
            count = reports_service.export_sales_csv(path, date_from, date_to)
        except OSError as exc:
            error(self, "Error", f"No se pudo escribir el archivo.\n{exc}")
            return
        inform(self, "Exportado", f"{count} ventas guardadas en:\n{path}")


def _date_edit(initial: QDate) -> QDateEdit:
    widget = QDateEdit(initial)
    widget.setCalendarPopup(True)
    widget.setDisplayFormat("dd/MM/yyyy")
    widget.setMinimumHeight(36)
    widget.setStyleSheet(
        f"""
        QDateEdit {{
            background:{COLOR_WHITE}; border:1px solid {COLOR_BORDER};
            border-radius:6px; padding:0 8px; font-size:13px; color:{COLOR_PRIMARY};
        }}
        """
    )
    return widget


def _metric_card(title: str, value: str, color: str) -> QFrame:
    card = QFrame()
    card.setStyleSheet(
        f"""
        QFrame {{
            background:{COLOR_WHITE}; border-radius:8px;
            border-top:3px solid {color};
        }}
        QLabel {{ background:transparent; border:none; }}
        """
    )
    shadow(card, 8, "#0000000f")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 10, 14, 10)

    title_label = QLabel(title)
    title_label.setStyleSheet(
        f"color:{COLOR_TEXT_MUTED}; font-size:10px; font-weight:700;"
    )
    value_label = QLabel(value)
    value_label.setStyleSheet(f"color:{color}; font-size:18px; font-weight:800;")
    layout.addWidget(title_label)
    layout.addWidget(value_label)
    return card
