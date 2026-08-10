"""Base común de las vistas.

`MainWindow` llamaba `self.view_inv._load()`, `self.view_loans._load()`… con un
if/elif por índice. Con un contrato `refresh()` la navegación deja de conocer
los internos de cada vista.
"""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from zyra.config.theme import SPACE, Breakpoint
from zyra.ui.helpers import label
from zyra.ui.responsive import ResponsiveMixin


class BaseView(ResponsiveMixin, QWidget):
    """Vista con encabezado, `refresh()` y reacción a breakpoints."""

    #: Título mostrado en el encabezado; None omite el encabezado.
    title: str | None = None
    subtitle: str | None = None
    #: Permiso necesario para entrar. None = cualquiera con sesión.
    required_permission: str | None = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._root: QVBoxLayout | None = None

    # ── Construcción ─────────────────────────────────────────────────────

    def build_root(self) -> QVBoxLayout:
        """Layout raíz con el padding del breakpoint actual."""
        layout = QVBoxLayout(self)
        padding = self.breakpoint.content_padding
        layout.setContentsMargins(padding, SPACE[5], padding, padding)
        layout.setSpacing(SPACE[4])
        self._root = layout
        return layout

    def build_header(self, layout: QVBoxLayout) -> QHBoxLayout:
        """Encabezado: título y subtítulo a la izquierda, acciones a la derecha."""
        row = QHBoxLayout()
        row.setSpacing(SPACE[3])

        if self.title:
            column = QVBoxLayout()
            column.setSpacing(0)
            column.addWidget(label(self.title, role="title"))
            if self.subtitle:
                column.addWidget(label(self.subtitle, role="subtitle"))
            row.addLayout(column)

        row.addStretch()
        layout.addLayout(row)
        return row

    # ── Ciclo de vida ────────────────────────────────────────────────────

    def refresh(self) -> None:
        """Recarga los datos. Se invoca al navegar hacia la vista."""

    def on_enter(self) -> None:
        """Se entró a la vista. Por defecto, recarga."""
        self.refresh()

    def on_leave(self) -> None:
        """Se salió de la vista. Para detener timers o soltar recursos."""

    def on_breakpoint_changed(
        self, breakpoint: Breakpoint, previous: Breakpoint | None
    ) -> None:
        """Ajusta el padding al nuevo ancho."""
        if self._root is not None:
            padding = breakpoint.content_padding
            self._root.setContentsMargins(padding, SPACE[5], padding, padding)
