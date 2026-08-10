"""Canvas de matplotlib embebido en Qt, con helpers de estilo.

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

from zyra.config.theme import CHART_GRID, CHART_TICK, COLOR_TEXT_MUTED  # noqa: E402


class MplCanvas(FigureCanvas):
    def __init__(self, width: float = 5, height: float = 3, dpi: int = 100):
        self.fig = Figure(figsize=(width, height), dpi=dpi)
        self.fig.patch.set_facecolor("none")
        super().__init__(self.fig)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def reset(self) -> Axes:
        """Limpia y devuelve unos ejes listos para dibujar."""
        self.fig.clear()
        return self.fig.add_subplot(111)

    def render_empty(self, message: str = "Sin datos") -> None:
        ax = self.reset()
        ax.text(0.5, 0.5, message, ha="center", va="center", color=COLOR_TEXT_MUTED)
        ax.set_facecolor("none")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.spines[:].set_visible(False)
        self.fig.tight_layout()
        self.draw()


def style_axes(ax: Axes, money_axis: bool = True) -> None:
    """Look común: sin marco, grid tenue y eje Y en pesos."""
    ax.set_facecolor("none")
    ax.spines[:].set_visible(False)
    ax.tick_params(colors=CHART_TICK, labelsize=8)
    ax.grid(axis="y", color=CHART_GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    if money_axis:
        ax.yaxis.set_major_formatter(
            mticker.FuncFormatter(lambda value, _: f"${value:,.0f}")
        )
