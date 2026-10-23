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


def _today():
    """Hoy. Aparte para que una prueba pueda cambiarlo."""
    import datetime as _dt

    return _dt.date.today()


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
            row.addLayout(column, 1)

        row.addStretch()
        layout.addLayout(row)
        return row

    # ── Ciclo de vida ────────────────────────────────────────────────────

    #: Una vista que solo depende de los DATOS puede ponerlo en True: al volver a entrar no se recalcula si no hubo ninguna
    #: escritura a la base (ni cambió el día) desde la última vez. Las que muestran la hora o tienen su propio temporizador
    #: se quedan en False y recargan siempre.
    cache_by_revision = False
    _drawn_with: tuple | None = None

    def refresh(self) -> None:
        """Recarga los datos. Se invoca al navegar hacia la vista."""

    def invalidate(self) -> None:
        """Obliga a recalcular la próxima vez que se entre (cambió algo que no pasa por la base: permisos, ajustes)."""
        self._drawn_with = None

    def _data_key(self) -> tuple:
        from zyra.data import revision

        return (revision.current(), _today())

    def on_enter(self) -> None:
        """Se entró a la vista. Recarga, salvo que la vista lo permita y nada haya cambiado."""
        if self.cache_by_revision and self._drawn_with == self._data_key():
            return
        key = self._data_key()  # antes de leer: si algo cambia mientras se recarga, la próxima vez se recalcula
        self.refresh()
        if self.cache_by_revision:
            self._drawn_with = key

    def on_leave(self) -> None:
        """Se salió de la vista. Para detener timers o soltar recursos."""

    def on_breakpoint_changed(
        self, breakpoint: Breakpoint, previous: Breakpoint | None
    ) -> None:
        """Ajusta el padding al nuevo ancho."""
        if self._root is not None:
            padding = breakpoint.content_padding
            self._root.setContentsMargins(padding, SPACE[5], padding, padding)
