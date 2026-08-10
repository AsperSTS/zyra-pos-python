"""Dashboard: KPIs del día, gráficas y listas de atención."""

from __future__ import annotations

import datetime as _dt

from loguru import logger
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from zyra.config.settings import get_settings
from zyra.config.theme import (
    CHART_PALETTE,
    COLOR_ACCENT,
    COLOR_DANGER,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    COLOR_WARNING,
)
from zyra.core.formatting import fmt_money, fmt_qty, greeting_for
from zyra.services import catalog_service, loans_service, reports_service, sales_service
from zyra.ui.helpers import cell, clear_layout
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import KPICard, MplCanvas, PrimaryButton, SectionCard, StyledTable
from zyra.ui.widgets.charts import style_axes

HISTORY_DAYS = 14


class DashboardView(BaseView):
    def __init__(self, parent=None):
        super().__init__(parent)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")

        container = QWidget()
        container.setStyleSheet("background:transparent;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(28, 24, 28, 28)
        layout.setSpacing(20)

        layout.addLayout(self._build_header())

        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(14)
        layout.addLayout(self.kpi_grid)

        layout.addLayout(self._build_charts())
        layout.addLayout(self._build_tables())

        scroll.setWidget(container)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self.refresh()

        interval = max(10, get_settings().dashboard_refresh_seconds)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(interval * 1000)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        column = QVBoxLayout()
        self.lbl_greeting = QLabel()
        self.lbl_greeting.setStyleSheet(
            f"color:{COLOR_TEXT_MUTED}; font-size:14px;"
        )
        heading = QLabel("Dashboard")
        heading.setStyleSheet(
            f"color:{COLOR_PRIMARY}; font-size:28px; font-weight:800;"
        )
        column.addWidget(self.lbl_greeting)
        column.addWidget(heading)
        row.addLayout(column)
        row.addStretch()

        btn_refresh = PrimaryButton("Actualizar", "🔄", COLOR_PRIMARY)
        btn_refresh.setFixedWidth(140)
        btn_refresh.clicked.connect(self.refresh)
        row.addWidget(btn_refresh)
        return row

    def _build_charts(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)

        sales_card = SectionCard(f"Ventas Últimos {HISTORY_DAYS} Días")
        self.canvas_sales = MplCanvas(6, 3)
        sales_card.content_layout().addWidget(self.canvas_sales)
        row.addWidget(sales_card, 3)

        category_card = SectionCard("Ventas por Categoría")
        self.canvas_categories = MplCanvas(4, 3)
        category_card.content_layout().addWidget(self.canvas_categories)
        row.addWidget(category_card, 2)
        return row

    def _build_tables(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(14)

        top_card = SectionCard("🏆 Top 5 Productos")
        self.tbl_top = StyledTable(["Producto", "Vendidos", "Ingresos"])
        top_card.content_layout().addWidget(self.tbl_top)
        row.addWidget(top_card, 1)

        low_card = SectionCard("⚠️ Stock Bajo")
        self.tbl_low = StyledTable(["Producto", "Stock", "Mínimo"])
        low_card.content_layout().addWidget(self.tbl_low)
        row.addWidget(low_card, 1)

        loans_card = SectionCard("📒 Fiados Pendientes")
        self.tbl_loans = StyledTable(["Cliente", "Monto", "Días"])
        loans_card.content_layout().addWidget(self.tbl_loans)
        row.addWidget(loans_card, 1)
        return row

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        self._update_greeting()
        try:
            self._refresh_kpis()
            self._refresh_sales_chart()
            self._refresh_category_chart()
            self._refresh_tables()
        except Exception as exc:  # la UI nunca debe caerse por un query
            logger.exception(f"Error actualizando el dashboard: {exc}")

    def _update_greeting(self) -> None:
        now = _dt.datetime.now()
        fecha = now.strftime("%A %d de %B, %Y").capitalize()
        self.lbl_greeting.setText(f"{greeting_for(now)} — {fecha} 📅")

    def _refresh_kpis(self) -> None:
        summary = sales_service.today_summary()
        pending_loans = loans_service.total_pending()
        low_stock = len(catalog_service.low_stock_products(limit=999))

        clear_layout(self.kpi_grid)
        cards = [
            KPICard(
                "Ventas Hoy",
                fmt_money(summary["sales"]),
                "💰",
                COLOR_ACCENT,
                f"{int(summary['tickets'])} tickets",
                summary["trend"],
            ),
            KPICard(
                "Utilidad Bruta", fmt_money(summary["profit"]), "📈", COLOR_SUCCESS, "Hoy"
            ),
            KPICard(
                "Fiados Pendientes",
                fmt_money(pending_loans),
                "📒",
                COLOR_DANGER,
                "Por cobrar",
            ),
            KPICard(
                "Stock Bajo", str(low_stock), "📦", COLOR_WARNING, "Productos a surtir"
            ),
        ]
        for column, card in enumerate(cards):
            self.kpi_grid.addWidget(card, 0, column)

    def _refresh_sales_chart(self) -> None:
        rows = reports_service.sales_by_day(HISTORY_DAYS)
        if not rows:
            self.canvas_sales.render_empty()
            return

        labels = [day[-5:] for day, _ in rows]
        totals = [total for _, total in rows]
        positions = range(len(rows))

        ax = self.canvas_sales.reset()
        ax.fill_between(positions, totals, alpha=0.15, color=COLOR_ACCENT)
        ax.plot(
            positions, totals, color=COLOR_ACCENT, linewidth=2.5, marker="o", markersize=5
        )
        ax.set_xticks(list(positions))
        ax.set_xticklabels(labels, rotation=45, fontsize=8)
        style_axes(ax)
        self.canvas_sales.fig.tight_layout()
        self.canvas_sales.draw()

    def _refresh_category_chart(self) -> None:
        rows = reports_service.sales_by_category(HISTORY_DAYS)
        if not rows:
            self.canvas_categories.render_empty()
            return

        names = [name for name, _ in rows]
        values = [value for _, value in rows]
        colors = [CHART_PALETTE[i % len(CHART_PALETTE)] for i in range(len(names))]

        ax = self.canvas_categories.reset()
        _wedges, _texts, autotexts = ax.pie(
            values,
            labels=None,
            colors=colors,
            autopct="%1.0f%%",
            startangle=90,
            pctdistance=0.75,
            wedgeprops=dict(width=0.55, edgecolor="white", linewidth=2),
        )
        for text in autotexts:
            text.set_fontsize(8)
            text.set_color("white")
        ax.legend(
            names,
            loc="lower center",
            bbox_to_anchor=(0.5, -0.15),
            ncol=2,
            fontsize=7,
            frameon=False,
        )
        ax.set_facecolor("none")
        self.canvas_categories.fig.tight_layout()
        self.canvas_categories.draw()

    def _refresh_tables(self) -> None:
        top = reports_service.top_products(HISTORY_DAYS, limit=5)
        self.tbl_top.setRowCount(len(top))
        for row, (name, qty, revenue) in enumerate(top):
            self.tbl_top.setItem(row, 0, cell(name))
            self.tbl_top.setItem(row, 1, cell(fmt_qty(qty)))
            self.tbl_top.setItem(row, 2, cell(fmt_money(revenue)))

        low = catalog_service.low_stock_products(limit=8)
        self.tbl_low.setRowCount(len(low))
        for row, product in enumerate(low):
            self.tbl_low.setItem(row, 0, cell(product.name))
            out_of_stock = product.stock <= 0
            self.tbl_low.setItem(
                row,
                1,
                cell(
                    fmt_qty(product.stock),
                    color=COLOR_DANGER if out_of_stock else None,
                    bold=out_of_stock,
                ),
            )
            self.tbl_low.setItem(row, 2, cell(fmt_qty(product.stock_min)))

        loans = loans_service.list_pending(limit=8)
        self.tbl_loans.setRowCount(len(loans))
        for row, loan in enumerate(loans):
            self.tbl_loans.setItem(row, 0, cell(loan.customer_name))
            self.tbl_loans.setItem(row, 1, cell(fmt_money(loan.pending)))
            self.tbl_loans.setItem(
                row,
                2,
                cell(
                    f"{loan.days_old}d",
                    color=COLOR_DANGER if loan.days_old > 7 else None,
                ),
            )
