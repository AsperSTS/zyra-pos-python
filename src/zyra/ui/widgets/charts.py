"""Gráficas de matplotlib embebidas en Qt, con el estilo de la app.

`matplotlib.use("QtAgg")` va aquí y no en el arranque: es el único módulo que
necesita el backend, y hacerlo al importar la app forzaba a matplotlib a cargar
Qt antes de que existiera la QApplication.
"""

from __future__ import annotations

from html import escape

import matplotlib

matplotlib.use("QtAgg")

import matplotlib.ticker as mticker  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.backends.backend_qtagg import (  # noqa: E402
    FigureCanvasQTAgg as FigureCanvas,
)
from matplotlib.figure import Figure  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (  # noqa: E402
    CHART_BAR,
    CHART_GRID,
    CHART_PRIMARY,
    CHART_TICK,
    COLOR_TEXT_MUTED,
    DANGER,
    INFO,
    INK,
    SUCCESS,
    WARNING,
)
from zyra.core.formatting import fmt_money, fmt_money_short  # noqa: E402


class MplCanvas(FigureCanvas):
    def __init__(self, width: float = 5, height: float = 3, dpi: int = 100):
        self.fig = Figure(figsize=(width, height), dpi=dpi, layout="constrained")
        self._bar_labels: tuple[list[str], int] | None = None
        self._bar_values: list[float] = []
        self._bar_current: list[bool] = []
        self._value_labels = []
        self._selected_bar: int | None = None
        self._donut_total = None
        self._donut_caption = None
        self._donut_percentages = []
        self.fig.patch.set_facecolor("none")
        super().__init__(self.fig)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setObjectName("ZyraChart")
        self.setStyleSheet("QWidget#ZyraChart { background: transparent; }")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.mpl_connect("motion_notify_event", self._hover_bar)

    def reset(self) -> Axes:
        """Limpia y devuelve unos ejes listos para dibujar."""
        self.fig.clear()
        self._bar_labels = None
        self._bar_values = []
        self._bar_current = []
        self._value_labels = []
        self._selected_bar = None
        self._donut_total = None
        self._donut_caption = None
        self._donut_percentages = []
        self.setToolTip("")
        self.setAccessibleDescription("")
        QToolTip.hideText()
        return self.fig.add_subplot(111)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit_ticks()

    def _fit_ticks(self) -> None:
        if not self._bar_labels or not self.fig.axes:
            return
        labels, limit = self._bar_labels
        count = min(limit, max(2, self.width() // 60))
        step = max(1, (len(labels) + count - 1) // count)
        positions = list(range(0, len(labels), step))
        self.fig.axes[0].set_xticks(positions)
        self.fig.axes[0].set_xticklabels(labels[::step])

    def draw(self) -> None:
        """Mide los textos dibujados; adapta etiquetas también al redimensionar."""
        self._fit_ticks()
        super().draw()
        renderer = self.get_renderer()
        changed = False
        if self._value_labels:
            bounds = self.fig.bbox
            occupied = []
            priority = sorted(range(len(self._value_labels)), key=lambda i: (
                i != self._selected_bar,
                not self._bar_current[i],
                -abs(self._bar_values[i]),
                i,
            ))
            for index in priority:
                text = self._value_labels[index]
                was_visible = text.get_visible()
                text.set_visible(True)
                rect = text.get_window_extent(renderer).expanded(1.12, 1.15)
                fits = (bounds.contains(rect.x0, rect.y0) and
                        bounds.contains(rect.x1, rect.y1) and
                        not any(rect.overlaps(other) for other in occupied))
                text.set_visible(fits)
                changed |= was_visible != fits
                if fits:
                    occupied.append(rect)
        if self._donut_total is not None:
            text = self._donut_total
            ax = self.fig.axes[0]
            left = ax.transData.transform((-0.57, 0))[0]
            right = ax.transData.transform((0.57, 0))[0]
            compact = ax.bbox.height / self.devicePixelRatioF() < 150
            self._donut_caption.set_visible(not compact)
            text.set_position((0, 0 if compact else 0.08))
            text.set_fontsize(12)
            width = text.get_window_extent(renderer).width
            if width > right - left:
                text.set_fontsize(max(7, 12 * (right - left) / width))
            occupied = [text.get_window_extent(renderer)]
            if not compact:
                occupied.append(self._donut_caption.get_window_extent(renderer))
            for percentage in self._donut_percentages:
                percentage.set_visible(True)
                rect = percentage.get_window_extent(renderer).expanded(1.1, 1.1)
                visible = (bool(percentage.get_text()) and not compact and
                           self.fig.bbox.contains(rect.x0, rect.y0) and
                           self.fig.bbox.contains(rect.x1, rect.y1) and
                           not any(rect.overlaps(other) for other in occupied))
                percentage.set_visible(visible)
                if visible:
                    occupied.append(rect)
            changed = True
        if changed:
            super().draw()

    def _bar_detail(self, index: int) -> str:
        if self._bar_labels is None:
            raise IndexError("No hay una serie activa.")
        return f"{self._bar_labels[0][index]}: {fmt_money(self._bar_values[index])}"

    def _select_bar(self, index: int) -> None:
        if index == self._selected_bar:
            return
        self._selected_bar = index
        for position, bar in enumerate(self.fig.axes[0].patches):
            bar.set_edgecolor(INK)
            bar.set_linewidth(1.5 if position == index else 0)
        detail = self._bar_detail(index)
        self.setToolTip(detail)
        self.setAccessibleDescription(detail)
        self.draw_idle()

    def _hover_bar(self, event) -> None:
        if not self._bar_values or event.inaxes not in self.fig.axes or event.xdata is None:
            QToolTip.hideText()
            return
        index = round(event.xdata)
        if 0 <= index < len(self._bar_values) and abs(event.xdata - index) <= 0.45:
            self._select_bar(index)
            from PySide6.QtGui import QCursor

            QToolTip.showText(QCursor.pos(), f"<span>{escape(self._bar_detail(index))}</span>", self)
        else:
            QToolTip.hideText()

    def keyPressEvent(self, event):  # noqa: N802
        if self._bar_values and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End):
            index = self._selected_bar if self._selected_bar is not None else 0
            if event.key() == Qt.Key_Home:
                index = 0
            elif event.key() == Qt.Key_End:
                index = len(self._bar_values) - 1
            else:
                index = max(0, min(len(self._bar_values) - 1,
                                   index + (1 if event.key() == Qt.Key_Right else -1)))
            self._select_bar(index)
            QToolTip.showText(self.mapToGlobal(QPoint(self.width() // 2, self.height() - 12)),
                              f"<span>{escape(self._bar_detail(index))}</span>", self)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):  # noqa: N802
        super().focusInEvent(event)
        if self._bar_values:
            self._select_bar(self._selected_bar if self._selected_bar is not None else 0)

    def leaveEvent(self, event):  # noqa: N802
        QToolTip.hideText()
        super().leaveEvent(event)

    def render_empty(self, message: str = "Sin datos todavía") -> None:
        ax = self.reset()
        text = ax.text(0.5, 0.5, message, ha="center", va="center",
                       color=COLOR_TEXT_MUTED, fontsize=10, wrap=True)
        text.set_in_layout(False)
        ax.set_facecolor("none")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.spines[:].set_visible(False)
        self.draw()


def style_axes(ax: Axes, money_axis: bool = True) -> None:
    """Look común: sin marco, grid tenue y eje Y en pesos abreviados."""
    ax.set_facecolor("none")
    ax.spines[:].set_visible(False)
    ax.tick_params(colors=CHART_TICK, labelsize=9, length=0, pad=6)
    ax.grid(axis="y", color=CHART_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if money_axis:
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda value, _: fmt_money_short(value)))
        ax.yaxis.set_major_locator(mticker.MaxNLocator(nbins=4, min_n_ticks=3))


def draw_bars(
    canvas: MplCanvas,
    labels: list[str],
    values: list[float],
    current: list[bool],
    max_labels: int = 16,
) -> None:
    """Valores directos sin superposición; importes exactos con ratón o teclado."""
    if len(labels) != len(values) or len(current) != len(values):
        raise ValueError("Las etiquetas, valores y estados deben tener la misma longitud.")
    if not values or not any(values):
        canvas.render_empty("Todavía no hay ventas en este período")
        return

    selected = (canvas._selected_bar if canvas._bar_labels and
                canvas._bar_labels[0] == labels else None)
    ax = canvas.reset()
    canvas._bar_values = list(values)
    canvas._bar_current = list(current)
    canvas._selected_bar = selected
    positions = list(range(len(values)))
    colors = [DANGER if value < 0 else CHART_PRIMARY if is_now else CHART_BAR
              for value, is_now in zip(values, current, strict=True)]
    width = 0.62 if len(values) <= 16 else 0.72
    bars = ax.bar(positions, values, color=colors, width=width, zorder=3)

    # Esquinas redondeadas no hay en matplotlib; se compensa con barras
    # angostas y sin borde, que se leen limpias.
    for index, bar in enumerate(bars):
        bar.set_edgecolor(INK)
        bar.set_linewidth(1.5 if index == selected else 0)

    for index, value in enumerate(values):
        canvas._value_labels.append(ax.annotate(
                fmt_money_short(value),
                (positions[index], value),
                textcoords="offset points",
                xytext=(0, -14 if value < 0 else 6),
                ha="center",
                fontsize=8,
                fontweight="bold",
                color=INK,
            ))

    canvas._bar_labels = (labels, max_labels)
    canvas._fit_ticks()
    low, high = min(0, *values), max(0, *values)
    span = high - low
    ax.set_ylim(low - span * 0.30 if low < 0 else 0, high + span * 0.30)
    if low < 0:
        ax.axhline(0, color=CHART_TICK, linewidth=1)
    ax.set_xlim(-0.9, len(values) - 0.1)
    style_axes(ax)
    canvas.setAccessibleName("Ventas por período; flechas para consultar cada importe")
    canvas.setAccessibleDescription("; ".join(canvas._bar_detail(i) for i in positions))
    if selected is not None:
        detail = canvas._bar_detail(selected)
        canvas.setToolTip(detail)
        canvas.setAccessibleDescription(detail)
    canvas.draw()


# Paleta categórica: índices y porcentajes también identifican cada segmento.
DONUT_COLORS = (INK, SUCCESS, WARNING, INFO)


def draw_donut(canvas: MplCanvas, values: list[float]) -> None:
    """Dona de hasta cuatro categorías; los valores exactos viven en la leyenda."""
    if not values or sum(values) <= 0:
        canvas.render_empty("Sin ventas")
        return
    ax = canvas.reset()
    wedges, _, percentages = ax.pie(values, colors=DONUT_COLORS[:len(values)], startangle=90, counterclock=False,
           wedgeprops={"width": 0.30, "edgecolor": "white", "linewidth": 2},
           autopct=lambda pct: f"{pct:.1f}%" if pct >= 5 else "",
           pctdistance=0.84, textprops={"fontsize": 8, "color": "white", "weight": "bold"})
    # El texto permanece dentro del hueco incluso en la tarjeta compacta.
    canvas._donut_total = ax.text(0, 0.08, fmt_money_short(sum(values)), ha="center", va="center",
            fontsize=12, fontweight="bold", color=INK)
    canvas._donut_caption = ax.text(0, -0.22, "vendido", ha="center", fontsize=8, color=COLOR_TEXT_MUTED)
    canvas._donut_percentages = percentages
    ax.set_aspect("equal")
    for wedge, text in zip(wedges, percentages, strict=True):
        text.set_bbox({"facecolor": wedge.get_facecolor(), "edgecolor": "none", "pad": 1})
    canvas.draw()


class CategoryDonut(QWidget):
    """Dona con leyenda textual y porcentajes; no depende sólo del color."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.canvas = MplCanvas(2, 2)
        self.canvas.setMinimumHeight(70)
        layout.addWidget(self.canvas, 1)
        # La leyenda tiene su propio desplazamiento: en una ventana baja, la
        # dona se achica y las categorías extra se recorren dentro de su lista,
        # sin empujar la pantalla entera hacia abajo.
        legend_host = QWidget()
        self.legend = QVBoxLayout(legend_host)
        self.legend.setContentsMargins(0, 0, 0, 0)
        self.legend.setSpacing(4)
        self.legend_scroll = QScrollArea()
        self.legend_scroll.setFrameShape(QFrame.NoFrame)
        self.legend_scroll.setWidgetResizable(True)
        self.legend_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.legend_scroll.setMinimumHeight(60)
        self.legend_scroll.setWidget(legend_host)
        layout.addWidget(self.legend_scroll, 0)

    def set_categories(self, categories) -> None:
        categories = list(categories)
        from zyra.ui.helpers import clear_layout
        from zyra.ui.widgets.cards import ElidedLabel

        signature = tuple((c.name, c.revenue, c.share_pct) for c in categories)
        if getattr(self, "_categories_signature", None) == signature:
            return
        clear_layout(self.legend)
        draw_donut(self.canvas, [c.revenue for c in categories])
        self.setAccessibleName("Ventas por categoría")
        self.setAccessibleDescription("; ".join(
            f"{c.name}: {c.share_pct:.1f}%, {fmt_money(c.revenue)}" for c in categories))
        for index, category in enumerate(categories):
            row = QHBoxLayout()
            row.setSpacing(6)
            dot = QLabel(str(index + 1))
            dot.setAlignment(Qt.AlignCenter)
            dot.setFixedSize(18, 18)
            dot.setStyleSheet(f"background:{DONUT_COLORS[index]};color:white;border-radius:9px;font-size:10px;")
            row.addWidget(dot)
            name = ElidedLabel(category.name.title())
            name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            detail = f"<span>{escape(category.name)}: {fmt_money(category.revenue)}</span>"
            name.setToolTip(detail)
            name.setAccessibleName(category.name)
            row.addWidget(name, 1)
            value = QLabel(f"{category.share_pct:.1f}%\n{fmt_money_short(category.revenue)}")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setToolTip(detail)
            value.setStyleSheet("font-size:11px;")
            row.addWidget(value)
            self.legend.addLayout(row)
        self._categories_signature = signature
