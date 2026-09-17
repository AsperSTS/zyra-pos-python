"""Gráficas de matplotlib embebidas en Qt, con el estilo de la app.

`matplotlib.use("QtAgg")` va aquí y no en el arranque: es el único módulo que
necesita el backend, y hacerlo al importar la app forzaba a matplotlib a cargar
Qt antes de que existiera la QApplication.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("QtAgg")

import matplotlib.ticker as mticker  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.backends.backend_qtagg import (  # noqa: E402
    FigureCanvasQTAgg as FigureCanvas,
)
from matplotlib.figure import Figure  # noqa: E402
from PySide6.QtWidgets import QSizePolicy  # noqa: E402

from zyra.config.theme import (  # noqa: E402
    CHART_BAR,
    CHART_GRID,
    CHART_PRIMARY,
    CHART_TICK,
    COLOR_TEXT_MUTED,
    INK,
)
from zyra.core.formatting import fmt_money_short  # noqa: E402


class MplCanvas(FigureCanvas):
    def __init__(self, width: float = 5, height: float = 3, dpi: int = 100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.fig.patch.set_facecolor("none")
        super().__init__(self.fig)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setObjectName("ZyraChart")
        self.setStyleSheet("QWidget#ZyraChart { background: transparent; }")

    def reset(self) -> Axes:
        """Limpia y devuelve unos ejes listos para dibujar."""
        self.fig.clear()
        return self.fig.add_subplot(111)

    def render_empty(self, message: str = "Sin datos todavía") -> None:
        ax = self.reset()
        ax.text(0.5, 0.5, message, ha="center", va="center", color=COLOR_TEXT_MUTED, fontsize=10)
        ax.set_facecolor("none")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.spines[:].set_visible(False)
        self.fig.tight_layout()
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
    """Barras con la del momento actual resaltada.

    La barra actual va en carbón y las demás en gris (5.3:1 entre sí) y además
    **lleva su valor escrito encima**: se distingue por contraste y por texto,
    no sólo por color. Si hay demasiadas barras (el mes tiene 30), se
    etiqueta el eje una de cada N para que no se encimen.
    """
    if not values or not any(values):
        canvas.render_empty("Todavía no hay ventas en este período")
        return

    ax = canvas.reset()
    positions = list(range(len(values)))
    colors = [CHART_PRIMARY if is_now else CHART_BAR for is_now in current]
    width = 0.62 if len(values) <= 16 else 0.72
    bars = ax.bar(positions, values, color=colors, width=width, zorder=3)

    # Esquinas redondeadas no hay en matplotlib; se compensa con barras
    # angostas y sin borde, que se leen limpias.
    for bar in bars:
        bar.set_linewidth(0)

    top = max(values)
    for index, (is_now, value) in enumerate(zip(current, values, strict=False)):
        if (is_now and value) or (value == top and not any(current)):
            ax.annotate(
                fmt_money_short(value),
                (positions[index], value),
                textcoords="offset points",
                xytext=(0, 6),
                ha="center",
                fontsize=9,
                fontweight="bold",
                color=INK,
            )

    step = max(1, len(labels) // max_labels + (1 if len(labels) % max_labels else 0))
    ax.set_xticks(positions[::step])
    ax.set_xticklabels(labels[::step])
    ax.set_ylim(0, top * 1.18)
    style_axes(ax)
    canvas.fig.tight_layout(pad=0.6)
    canvas.draw()
