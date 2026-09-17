"""Insights: qué está pasando en el negocio y qué hacer al respecto."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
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
from zyra.services import insights_service
from zyra.services.insights_service import (
    SEVERITY_CRITICAL,
    SEVERITY_GOOD,
    SEVERITY_WARNING,
    Insight,
)
from zyra.ui.helpers import clear_layout, label
from zyra.ui.icons import pixmap
from zyra.ui.responsive import ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import Card, EmptyState, KPICard, StyledCombo

PERIOD_OPTIONS = [("7", "Últimos 7 días"), ("30", "Últimos 30 días"), ("90", "Últimos 3 meses")]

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
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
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
        title.setStyleSheet(f"font-size:15px; font-weight:700; color:{accent};")
        title.setWordWrap(True)
        column.addWidget(title)

        detail = label(insight.detail, role="subtitle")
        detail.setWordWrap(True)
        column.addWidget(detail)

        if insight.action:
            action = label(f"→ {insight.action}")
            action.setWordWrap(True)
            action.setStyleSheet("font-size:12px; font-weight:600;")
            column.addWidget(action)

        layout.addLayout(column, 1)


class InsightsView(BaseView):
    title = "Insights"
    subtitle = "Lo que los números dicen de tu negocio"
    required_permission = "ver_insights"

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = self.build_root()
        header = self.build_header(layout)

        self.cmb_period = StyledCombo(min_width=170)
        for value, text in PERIOD_OPTIONS:
            self.cmb_period.addItem(text, int(value))
        self.cmb_period.setCurrentIndex(1)
        self.cmb_period.currentIndexChanged.connect(lambda _: self.refresh())
        header.addWidget(self.cmb_period)

        self.metrics = ResponsiveGrid(min_item_width=200)
        layout.addWidget(self.metrics)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)

        container = QWidget()
        self.insight_layout = QVBoxLayout(container)
        self.insight_layout.setContentsMargins(0, 0, SPACE[2], 0)
        self.insight_layout.setSpacing(SPACE[3])
        self.insight_layout.addStretch()

        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

    def refresh(self) -> None:
        days = self.cmb_period.currentData() or 30
        self._render_metrics(days)
        self._render_insights(days)

    def _render_metrics(self, days: int) -> None:
        metrics = insights_service.headline_metrics(days)
        cards = [
            KPICard("Ventas", fmt_money(metrics.revenue), "cobrar",
                    subtitle=f"{metrics.tickets} tickets", hero=True),
            KPICard("Utilidad", fmt_money(metrics.profit), "sube",
                    subtitle=f"margen {metrics.margin_pct:.0f}%", tone="success"),
            KPICard("Gastos", fmt_money(metrics.expenses), "gastos", tone="warning"),
            KPICard(
                "Queda libre",
                fmt_money(metrics.net),
                "billetera",
                accent=DANGER if metrics.net < 0 else "",
                subtitle="después de gastos",
                tone="danger" if metrics.net < 0 else "success",
            ),
            KPICard("Ticket promedio", fmt_money(metrics.avg_ticket), "ticket"),
        ]
        self.metrics.set_widgets(cards)

    def _render_insights(self, days: int) -> None:
        clear_layout(self.insight_layout)
        results = insights_service.all_insights(days)

        if not results:
            self.insight_layout.addWidget(
                EmptyState(
                    "buscar",
                    "Todavía no hay suficiente información",
                    "Registra ventas durante unos días y aquí aparecerán "
                    "observaciones sobre tu negocio.",
                )
            )
            self.insight_layout.addStretch()
            return

        for insight in results:
            self.insight_layout.addWidget(InsightCard(insight))
        self.insight_layout.addStretch()
