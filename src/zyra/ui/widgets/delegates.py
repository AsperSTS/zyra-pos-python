"""Celdas que se PINTAN en vez de crearse como widgets.

Una tabla de 600 productos con una insignia y cuatro botones por fila eran 3,000 widgets creados de golpe en el hilo de la
interfaz: Inventario tardaba ~1 s en una Mac M1 con la ventana congelada (y el ratón "pegado"), y bastante más en una PC
vieja. Estos delegados dibujan lo mismo (la insignia y los íconos de acción) solo para las filas que se ven, sin crear
nada por fila: abrir la pantalla pasa de cientos de milisegundos a unos pocos.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QToolTip

from zyra.config.theme import (
    DANGER,
    DANGER_BG,
    INFO,
    INFO_BG,
    INK,
    NEUTRAL_50,
    NEUTRAL_100,
    NEUTRAL_600,
    SUCCESS,
    SUCCESS_BG,
    WARNING,
    WARNING_BG,
)
from zyra.ui.icons import icon as make_icon

#: Rol donde viene lo que hay que dibujar. En la insignia: (texto, tono, tooltip). En las acciones: lista de `RowAction`.
DRAW_ROLE = Qt.UserRole + 1

_BADGE_TONES = {
    "success": (SUCCESS_BG, SUCCESS),
    "warning": (WARNING_BG, WARNING),
    "danger": (DANGER_BG, DANGER),
    "info": (INFO_BG, INFO),
    "neutral": (NEUTRAL_100, NEUTRAL_600),
}


class BadgeDelegate(QStyledItemDelegate):
    """Insignia de estado (texto + color) en una celda. Los datos van en `DRAW_ROLE` como `(texto, tono, tooltip)`."""

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802 - API de Qt
        data = index.data(DRAW_ROLE)
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight().color().lighter(185))
        if not data:
            return
        text, tone, _tip = data
        background, color = _BADGE_TONES.get(tone, _BADGE_TONES["neutral"])
        font = QFont(option.font)
        font.setWeight(QFont.DemiBold)
        font.setPixelSize(12)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(text) + 20
        pill = QRect(option.rect.left() + 8, option.rect.center().y() - 11, min(width, option.rect.width() - 12), 22)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(QRectF(pill), 11, 11)
        painter.setPen(QColor(color))
        painter.drawText(pill, Qt.AlignCenter, painter.fontMetrics().elidedText(text, Qt.ElideRight, pill.width() - 12))
        painter.restore()

    def helpEvent(self, event, view, option, index) -> bool:  # noqa: N802
        data = index.data(DRAW_ROLE)
        if event.type() == QEvent.ToolTip and data and data[2]:
            QToolTip.showText(event.globalPos(), data[2], view)
            return True
        return super().helpEvent(event, view, option, index)


class RowAction:
    """Un botón de ícono de una fila: `key` lo identifica al hacer clic."""

    __slots__ = ("key", "icon", "tooltip", "danger")

    def __init__(self, key: str, icon: str, tooltip: str, danger: bool = False):
        self.key, self.icon, self.tooltip, self.danger = key, icon, tooltip, danger


class ActionsDelegate(QStyledItemDelegate):
    """Fila de botones de ícono pintados. Emite `triggered(fila, clave)` al hacer clic; la fila se ve igual que con botones
    reales (fondo, borde, ícono, resaltado al pasar el ratón) y cada uno trae su descripción al detenerse encima."""

    triggered = Signal(int, str)
    BUTTON = 32
    GAP = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover: tuple[int, int] | None = None  # (fila, posición del botón)
        self._pressed: tuple[int, int] | None = None
        self._icons: dict[tuple[str, str], object] = {}

    # ── geometría ────────────────────────────────────────────────────────

    def _rects(self, cell: QRect, count: int) -> list[QRect]:
        top = cell.center().y() - self.BUTTON // 2
        return [QRect(cell.left() + 6 + n * (self.BUTTON + self.GAP), top, self.BUTTON, self.BUTTON) for n in range(count)]

    def _button_at(self, option_rect: QRect, actions, pos: QPoint) -> int | None:
        for n, rect in enumerate(self._rects(option_rect, len(actions))):
            if rect.contains(pos):
                return n
        return None

    def _icon(self, name: str, color: str):
        key = (name, color)
        if key not in self._icons:
            self._icons[key] = make_icon(name, color)
        return self._icons[key]

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        actions = index.data(DRAW_ROLE) or []
        return QSize(12 + len(actions) * (self.BUTTON + self.GAP), self.BUTTON + 8)

    # ── dibujo ───────────────────────────────────────────────────────────

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802
        actions = index.data(DRAW_ROLE) or []
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight().color().lighter(185))
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        for n, (action, rect) in enumerate(zip(actions, self._rects(option.rect, len(actions)))):
            hovered = self._hover == (index.row(), n)
            pressed = self._pressed == (index.row(), n)
            if action.danger:
                background = QColor("#FBD9CB" if hovered or pressed else DANGER_BG)
                border, tint = background, DANGER
            else:
                background = QColor(NEUTRAL_100 if pressed else NEUTRAL_50 if hovered else "#FFFFFF")
                border, tint = QColor("#A2A6B0" if hovered else "#D1D3D9"), INK
            painter.setPen(QPen(border, 1))
            painter.setBrush(background)
            painter.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            self._icon(action.icon, tint).paint(painter, rect.adjusted(7, 7, -7, -7))
        painter.restore()

    # ── ratón ────────────────────────────────────────────────────────────

    def editorEvent(self, event, model, option, index) -> bool:  # noqa: N802
        actions = index.data(DRAW_ROLE) or []
        view = self.parent()
        if event.type() == QEvent.MouseMove:
            hit = self._button_at(option.rect, actions, event.position().toPoint())
            hover = None if hit is None else (index.row(), hit)
            if hover != self._hover:
                self._hover = hover
                view.viewport().update()
                if view.viewport().cursor().shape() != (Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor):
                    view.viewport().setCursor(Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor)
            return False
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            hit = self._button_at(option.rect, actions, event.position().toPoint())
            self._pressed = None if hit is None else (index.row(), hit)
            if hit is not None:
                view.viewport().update()
                return True  # no selecciona la fila ni abre el editor
            return False
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            hit = self._button_at(option.rect, actions, event.position().toPoint())
            pressed, self._pressed = self._pressed, None
            view.viewport().update()
            if hit is not None and pressed == (index.row(), hit):
                self.triggered.emit(index.row(), actions[hit].key)
                return True
            return False
        return False

    def helpEvent(self, event, view, option, index) -> bool:  # noqa: N802
        actions = index.data(DRAW_ROLE) or []
        if event.type() == QEvent.ToolTip:
            hit = self._button_at(option.rect, actions, event.pos())
            if hit is not None:
                QToolTip.showText(event.globalPos(), actions[hit].tooltip, view)
                return True
            QToolTip.hideText()
        return super().helpEvent(event, view, option, index)

    def clear_hover(self) -> None:
        self._hover = self._pressed = None
