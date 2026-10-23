"""Layout responsive.

La UI vieja no era responsive en ningún sentido: `setFixedWidth(230)` en el
sidebar, `setFixedSize(380, 320)` en los diálogos, KPIs siempre en 4 columnas.
En una laptop de 13" las tablas se cortaban y los diálogos no cabían.

Aquí hay tres piezas:

- `ResponsiveMixin`: avisa a la vista cuando cambia el breakpoint, no en cada
  píxel del `resizeEvent`.
- `FlowLayout`: acomoda widgets en filas y salta de línea solo, como el texto.
- `ResponsiveGrid`: rejilla que cambia de columnas según el ancho.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QGridLayout, QLayout, QSizePolicy, QWidget

from zyra.config.theme import SPACE, Breakpoint, breakpoint_for


class ResponsiveMixin:
    """Da a un QWidget un `on_breakpoint_changed()`.

    Se llama sólo cuando el breakpoint cambia de verdad, no en cada píxel: si
    se reacomodara la UI en cada `resizeEvent`, arrastrar el borde de la
    ventana la haría parpadear.
    """

    _breakpoint: Breakpoint | None = None

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        current = breakpoint_for(event.size().width())
        if self._breakpoint is None or current.name != self._breakpoint.name:
            previous = self._breakpoint
            self._breakpoint = current
            self.on_breakpoint_changed(current, previous)

    def on_breakpoint_changed(
        self, breakpoint: Breakpoint, previous: Breakpoint | None
    ) -> None:
        """Reacomodar aquí. Por defecto no hace nada."""

    @property
    def breakpoint(self) -> Breakpoint:
        if self._breakpoint is None:
            self._breakpoint = breakpoint_for(self.width())
        return self._breakpoint

    @property
    def is_compact(self) -> bool:
        return self.breakpoint.name == "compacto"


class FlowLayout(QLayout):
    """Acomoda los widgets en fila y salta de línea cuando no caben.

    Qt no trae nada equivalente. Para las tarjetas KPI y los chips de
    estadísticas es lo correcto: en pantalla ancha van en una fila, en angosta
    se apilan solas sin que nadie calcule columnas.
    """

    def __init__(self, parent=None, margin: int = 0, spacing: int = SPACE[3]):
        super().__init__(parent)
        self._items: list = []
        self._spacing = spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:  # noqa: N802 - API de Qt
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._layout(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        # Su tamaño natural es una sola fila. Con el mínimo como sugerencia, Qt
        # calculaba la altura para el ancho más chico y apilaba los chips en tres
        # renglones (142 px) aunque caben en uno: el diálogo de abono medía 574.
        natural = sum(item.sizeHint().width() for item in self._items)
        natural += self._spacing * max(0, len(self._items) - 1)
        margins = self.contentsMargins()
        width = natural + margins.left() + margins.right()
        return QSize(width, self.heightForWidth(width))

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )

    def _layout(self, rect: QRect, apply: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._spacing
            # QRect.right() es inclusivo: comparar contra x + ancho evita que un renglón
            # que cabe justo (502 px en tres chips de 162) se parta por un píxel.
            if next_x - self._spacing > effective.x() + effective.width() and line_height > 0:
                x = effective.x()
                y += line_height + self._spacing
                next_x = x + hint.width() + self._spacing
                line_height = 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + margins.bottom()


class FlowRow(QWidget):
    """Fila que salta de línea y comunica al padre el alto necesario."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._flow = FlowLayout(self, margin=0, spacing=SPACE[3])
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def add(self, widget: QWidget) -> None:
        self._flow.addWidget(widget)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._flow.heightForWidth(width)

    def sizeHint(self):  # noqa: N802
        hint = self._flow.sizeHint()
        hint.setHeight(self.heightForWidth(max(self.width(), 400)))
        return hint

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        needed = self.heightForWidth(self.width())
        if needed != self.minimumHeight():
            self.setMinimumHeight(needed)


class ResponsiveGrid(QWidget):
    """Rejilla que cambia de número de columnas según el ancho disponible."""

    def __init__(self, min_item_width: int = 220, spacing: int = SPACE[3], parent=None):
        super().__init__(parent)
        self._min_item_width = min_item_width
        self._widgets: list[QWidget] = []
        self._columns = 0

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)

    def set_widgets(self, widgets: list[QWidget]) -> None:
        for widget in self._widgets:
            self._grid.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self._widgets = list(widgets)
        self._columns = 0
        self._relayout()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._relayout()

    def _relayout(self) -> None:
        if not self._widgets:
            return
        available = max(self.width(), self._min_item_width)
        columns = max(1, (available + self._grid.spacing()) // (self._min_item_width + self._grid.spacing()))
        columns = min(columns, len(self._widgets))
        if columns == self._columns:
            return

        self._columns = columns
        for widget in self._widgets:
            self._grid.removeWidget(widget)
        for index, widget in enumerate(self._widgets):
            self._grid.addWidget(widget, index // columns, index % columns)
        for column in range(self._grid.columnCount()):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
        self._grid.invalidate()
        self.updateGeometry()
