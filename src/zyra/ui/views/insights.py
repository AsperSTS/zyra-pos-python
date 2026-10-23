"""Insights: qué está pasando en el negocio y qué hacer al respecto."""

from __future__ import annotations

from functools import partial

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    DANGER,
    DANGER_BG,
    INFO,
    INFO_BG,
    SPACE,
    SUCCESS,
    SUCCESS_BG,
    WARNING,
    WARNING_BG,
)
from zyra.core.formatting import fmt_money
from zyra.services import auth_service, insights_service
from zyra.services.insights_service import (
    SEVERITY_CRITICAL,
    SEVERITY_GOOD,
    SEVERITY_WARNING,
    Insight,
)
from zyra.ui.data_refresh import DataRefreshController
from zyra.ui.helpers import clear_layout, label
from zyra.ui.icons import pixmap
from zyra.ui.pdf_export import PdfExportController
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Card,
    EmptyState,
    KPICard,
    SecondaryButton,
    SectionCard,
    StyledCombo,
)
from zyra.ui.widgets.charts import CategoryDonut
from zyra.ui.widgets.data_state import (
    DataState,
    financial_guide,
    metric_description,
    metric_period,
)

PERIOD_OPTIONS = [("7", "Últimos 7 días"), ("30", "Últimos 30 días"), ("90", "Últimos 3 meses"), ("365", "Último año")]
INSIGHTS_PER_PAGE = 2
#: Debajo de esta altura de ventana cabe una sola observación por página: dos
#: con su texto completo no caben en una laptop de 543 px y el texto se cortaba.
INSIGHTS_SHORT_HEIGHT = 600

SEVERITY_STYLE = {
    SEVERITY_CRITICAL: (DANGER, DANGER_BG),
    SEVERITY_WARNING: (WARNING, WARNING_BG),
    SEVERITY_GOOD: (SUCCESS, SUCCESS_BG),
}


class InsightCard(Card):
    """Una observación: título, explicación y qué hacer."""

    def __init__(self, insight: Insight, parent=None):
        super().__init__(parent)
        accent, background = SEVERITY_STYLE.get(insight.severity, (INFO, INFO_BG))
        self.setStyleSheet(f"#ZyraCard {{ border-left: 4px solid {accent}; }}")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[3], SPACE[5], SPACE[3])
        layout.setSpacing(SPACE[4])

        icon = QLabel()
        icon.setPixmap(pixmap(insight.icon, 22, accent))
        icon.setStyleSheet(f"background:{background}; border-radius:12px;")
        icon.setAlignment(Qt.AlignCenter)
        icon.setFixedSize(44, 44)
        layout.addWidget(icon, 0, Qt.AlignTop)

        column = QVBoxLayout()
        column.setSpacing(SPACE[1])

        title = label(insight.title)
        title.setStyleSheet(f"font-size:15px; font-weight:600; color:{accent};")
        title.setWordWrap(True)
        column.addWidget(title)

        detail = label(insight.detail, role="subtitle")
        detail.setWordWrap(True)
        column.addWidget(detail)

        if insight.action:
            action = label(f"→ {insight.action}")
            action.setWordWrap(True)
            action.setStyleSheet("font-size:12px;")
            column.addWidget(action)

        layout.addLayout(column, 1)


class InsightsView(BaseView):
    title = "Análisis del negocio"
    subtitle = "Qué está funcionando, qué cuesta dinero y qué conviene hacer"
    required_permission = "ver_insights"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overview = None
        self._refreshing = False
        self._pdf_export = PdfExportController(self)
        self._queries = DataRefreshController(self)
        self._queries.ready.connect(self._receive_data)
        self._queries.failed.connect(self._query_failed)

        layout = self.build_root()
        header = self.build_header(layout)

        self.cmb_period = StyledCombo(min_width=170)
        for value, text in PERIOD_OPTIONS:
            self.cmb_period.addItem(text, int(value))
        self.cmb_period.setCurrentIndex(1)
        self.cmb_period.setAccessibleName("Período del análisis del negocio")
        self.cmb_period.currentIndexChanged.connect(lambda _: self.request_refresh())
        header.addWidget(self.cmb_period)
        self.btn_pdf = SecondaryButton("PDF", "exportar")
        self.btn_pdf.setAccessibleName("Guardar análisis del negocio en PDF")
        self.btn_pdf.setEnabled(False)
        self.btn_pdf.clicked.connect(self._save_pdf)
        header.addWidget(self.btn_pdf)

        self.tabs = QTabWidget()
        summary = QWidget()
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(0, SPACE[2], 0, 0)
        self.metrics = ResponsiveGrid(min_item_width=160)
        summary_layout.addWidget(self.metrics)
        content = QHBoxLayout()
        content.setSpacing(SPACE[3])
        self.recommendation_card = SectionCard(
            "Siguiente decisión", "Prioridad según los datos del período", "insights", compact=True
        )
        self.recommendation_layout = QVBoxLayout()
        self.recommendation_layout.setSpacing(SPACE[2])
        self.recommendation_card.content_layout().addLayout(self.recommendation_layout)
        content.addWidget(self.recommendation_card, 3)
        self.category_card = SectionCard("Categorías que más venden", "Participación en ventas brutas", "etiqueta")
        self.category_donut = CategoryDonut()
        self.category_card.content_layout().addWidget(self.category_donut, 1)
        content.addWidget(self.category_card, 2)
        summary_layout.addLayout(content, 1)
        self.tabs.addTab(summary, "Resumen y decisiones")

        findings = QWidget()
        findings_layout = QVBoxLayout(findings)
        findings_layout.setContentsMargins(0, SPACE[2], 0, 0)
        findings_layout.setSpacing(SPACE[3])
        self.insight_layout = QVBoxLayout()
        self.insight_layout.setSpacing(SPACE[3])
        findings_layout.addLayout(self.insight_layout, 1)

        pager = QHBoxLayout()
        self.lbl_page = label("", role="caption")
        self.btn_previous = SecondaryButton("Anterior", "flecha_izquierda")
        self.btn_next = SecondaryButton("Siguiente", "flecha_derecha")
        self.btn_previous.clicked.connect(lambda: self._show_page(self._page - 1))
        self.btn_next.clicked.connect(lambda: self._show_page(self._page + 1))
        pager.addWidget(self.lbl_page)
        pager.addStretch()
        pager.addWidget(self.btn_previous)
        pager.addWidget(self.btn_next)
        findings_layout.addLayout(pager)
        self.tabs.addTab(findings, "Hallazgos")
        self.tabs.addTab(financial_guide(), "Cómo leer las cifras")
        self.data_state = DataState()
        self.data_state.retry.connect(self.refresh)
        self.data_state.content_layout.addWidget(self.tabs, 1)
        layout.addWidget(self.data_state, 1)
        self._page = 0
        self._insights: list[Insight] = []

    def _apply_data(self, days):
        self.data_state.prepare_content()
        self._render_overview(days)
        metrics = self._overview.metrics
        self.data_state.show_content(empty=metrics.tickets == 0 and metrics.refunds == 0 and metrics.expenses == 0)

    def on_enter(self):
        self.request_refresh()

    def request_refresh(self):
        self._overview = None
        self.btn_pdf.setEnabled(False)
        self.data_state.show_loading()
        self._queries.request(partial(insights_service.overview, self.cmb_period.currentData() or 30))

    def _receive_data(self, data):
        try:
            self._overview = data
            self._apply_data(data.days)
            self.btn_pdf.setEnabled(True)
        except Exception:
            logger.exception("Error dibujando análisis")
            self._query_failed(False)

    def _query_failed(self, denied):
        self._overview = None
        self.btn_pdf.setEnabled(False)
        self.data_state.show_error(denied=denied)

    def refresh(self) -> None:
        if self._refreshing:
            return
        self._queries.cancel()
        self._refreshing = True
        self.cmb_period.setEnabled(False)
        self.data_state.show_loading()
        days = self.cmb_period.currentData() or 30
        try:
            self._overview = insights_service.overview(days)
            self._apply_data(days)
        except auth_service.PermissionDenied:
            self._overview = None
            self.data_state.show_error(denied=True)
        except Exception:
            logger.exception("Error cargando el análisis del negocio")
            self._overview = None
            self.data_state.show_error()
        finally:
            self.cmb_period.setEnabled(True)
            self._refreshing = False
            self.btn_pdf.setEnabled(self._overview is not None)

    def _save_pdf(self) -> None:
        if self._overview is not None:
            self._pdf_export.save(self._overview.window)

    def on_leave(self) -> None:
        self._pdf_export.cancel()
        self._queries.cancel()

    def _render_overview(self, days: int) -> None:
        self._render_metrics(days)
        self._insights = self._overview.findings
        self._show_page(self._page)
        self.category_donut.set_categories(self._overview.categories)
        clear_layout(self.recommendation_layout)
        if self._insights:
            self.recommendation_layout.addWidget(InsightCard(self._insights[0]))
            caption = label(f"{len(self._insights)} observaciones disponibles en Hallazgos.", role="caption")
        else:
            caption = label("Todavía no hay datos suficientes para recomendar cambios. "
                            "Registra ventas, costos y gastos; aquí aparecerán decisiones concretas.", role="subtitle")
        caption.setWordWrap(True)
        self.recommendation_layout.addWidget(caption)
        explanation = label("Resultado estimado = utilidad menos gastos. Incluye fiados; "
                            "no equivale al efectivo disponible en caja.", role="caption")
        explanation.setWordWrap(True)
        self.recommendation_layout.addWidget(explanation)
        self.recommendation_layout.addStretch()

    def _render_metrics(self, days: int) -> None:
        metrics = self._overview.metrics
        window = self._overview.window
        period = metric_period(window)
        context = lambda definition: metric_description(window, definition)  # noqa: E731
        cards = [
            KPICard("Ventas netas", fmt_money(metrics.revenue), "cobrar",
                    subtitle=f"{metrics.tickets} tickets · promedio {fmt_money(metrics.avg_ticket)}",
                    trend=self._overview.revenue_change_pct, hero=True, period=period,
                    description=context("Ventas menos devoluciones, en pesos mexicanos (MXN). Incluye fiados; no equivale al efectivo disponible.")),
            KPICard("Utilidad estimada", fmt_money(metrics.profit), "sube",
                    subtitle=f"margen {metrics.margin_pct:.0f}%" if metrics.margin_pct is not None else "sin base para margen",
                    tone="danger" if metrics.profit < 0 else "success", period=period,
                    description=context("Ingresos netos menos costo histórico vendido, más costo histórico devuelto, en pesos mexicanos (MXN). Gastos aparte.")),
            KPICard("Gastos", fmt_money(metrics.expenses), "gastos", tone="warning", period=period,
                    subtitle="MXN · gastos registrados",
                    description=context("Gastos registrados en el período, en pesos mexicanos (MXN). No son compras de inventario.")),
            KPICard(
                "Resultado estimado",
                fmt_money(metrics.net),
                "billetera",
                accent=DANGER if metrics.net < 0 else "",
                subtitle="MXN · después de gastos",
                tone="danger" if metrics.net < 0 else "success",
                period=period,
                description=context("Utilidad estimada menos gastos registrados, en pesos mexicanos (MXN). No es saldo de caja ni predicción."),
            ),
        ]
        self.metrics.set_widgets(cards)

    def _per_page(self) -> int:
        return 1 if self.height() < INSIGHTS_SHORT_HEIGHT else INSIGHTS_PER_PAGE

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        shown = getattr(self, "_shown_per_page", None)
        if shown is not None and shown != self._per_page():
            # Se conserva la primera observación que se ve, en la página que le toca.
            self._show_page((self._page * shown) // self._per_page())

    def _show_page(self, page: int) -> None:
        clear_layout(self.insight_layout)
        per_page = self._per_page()
        self._shown_per_page = per_page
        total_pages = max(1, (len(self._insights) + per_page - 1) // per_page)
        self._page = max(0, min(page, total_pages - 1))

        if not self._insights:
            self.insight_layout.addWidget(
                EmptyState(
                    "buscar",
                    "Todavía no hay suficiente información",
                    "Registre ventas durante unos días y aquí aparecerán "
                    "observaciones sobre el negocio.",
                )
            )
        else:
            start = self._page * per_page
            for insight in self._insights[start:start + per_page]:
                self.insight_layout.addWidget(InsightCard(insight))
        self.insight_layout.addStretch()
        self.lbl_page.setText(f"Página {self._page + 1} de {total_pages}")
        self.btn_previous.setEnabled(self._page > 0)
        self.btn_next.setEnabled(self._page < total_pages - 1)
