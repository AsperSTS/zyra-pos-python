"""Modo DEBUG de layout: contornos de cada elemento encima de la ventana.

Sirve para acomodar pantallas sin adivinar. Cada nivel de anidación tiene su
color (ventana, tarjeta, fila, campo), y lo que se corta o se sale aparece en
rojo con el mismo detector que usan las pruebas. Pasar el ratón sobre un
elemento muestra su ficha: tamaño real contra ideal y mínimo, política de
tamaño, márgenes y la ruta de contenedores.

## Garantías

- **No mueve nada.** La capa es un widget hijo de la ventana, transparente al
  ratón, sin márgenes ni fondo: sólo pinta encima. Con el modo apagado queda
  oculta y la ventana se ve igual que sin ella.
- **Sólo en desarrollo.** En el binario compilado (`is_frozen()`) no se
  instala el atajo ni la capa, aunque se pase el argumento o la variable.

## Cómo se activa

- `Ctrl+Shift+D` (Cmd+Shift+D en Mac), desde cualquier ventana.
- `--debug-layout` al arrancar, o la variable `ZYRA_DEBUG_LAYOUT=1`.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QTabBar,
    QWidget,
)
from shiboken6 import isValid

from zyra.config.paths import is_frozen
from zyra.ui.debug.overflow import DEBUG_PREFIX, Finding, collect_overflow

ENV_VAR = "ZYRA_DEBUG_LAYOUT"
OVERLAY_NAME = f"{DEBUG_PREFIX}_overlay"
HUD_NAME = f"{DEBUG_PREFIX}_hud"
TOGGLE_KEY = Qt.Key_D
TOGGLE_MODIFIERS = Qt.ControlModifier | Qt.ShiftModifier
TICK_MS = 400
MAX_LISTED = 4
MAX_TEXT = 90

#: Un color por nivel de anidación.
LEVEL_COLORS = ("#22D3EE", "#E879F9", "#FBBF24", "#A3E635", "#60A5FA")
PROBLEM_COLOR = "#EF4444"
HOVER_COLOR = "#FACC15"


def is_debug_widget(widget: QWidget) -> bool:
    return widget.objectName().startswith(DEBUG_PREFIX)


def _outlined(widget: QWidget) -> bool:
    """Contenedores y controles: lo que define el layout. El resto sólo haría ruido."""
    if is_debug_widget(widget) or not widget.isVisible():
        return False
    if widget.width() <= 0 or widget.height() <= 0:
        return False
    return widget.layout() is not None or isinstance(
        widget, (QFrame, QAbstractButton, QLineEdit, QComboBox, QAbstractSpinBox, QTabBar)
    )


def _depth(widget: QWidget, host: QWidget) -> int:
    depth, parent = 0, widget.parentWidget()
    while parent is not None and parent is not host:
        depth += 1
        parent = parent.parentWidget()
    return depth


def _rect_in(widget: QWidget, host: QWidget) -> QRect:
    """Dónde está el widget dentro de la ventana, en coordenadas de la ventana."""
    return QRect(widget.mapTo(host, QPoint(0, 0)), widget.size())


def _label(widget: QWidget) -> str:
    name = widget.objectName()
    return f"{type(widget).__name__}#{name}" if name else type(widget).__name__


def _path(widget: QWidget, host: QWidget) -> str:
    chain: list[str] = []
    current: QWidget | None = widget
    while current is not None and current is not host:
        chain.append(_label(current))
        current = current.parentWidget()
    chain.append(_label(host))
    chain.reverse()
    if len(chain) <= 5:
        return " > ".join(chain)
    return "… > " + " > ".join(chain[-5:])


def _enum_name(value) -> str:
    return getattr(value, "name", None) or str(value)


def describe(widget: QWidget, host: QWidget) -> str:
    """Ficha de un elemento: lo que hace falta para acomodarlo."""
    size, ideal, minimum = widget.size(), widget.sizeHint(), widget.minimumSizeHint()
    policy = widget.sizePolicy()
    lines = [
        _label(widget),
        f"tamaño {size.width()}×{size.height()} · ideal {ideal.width()}×{ideal.height()}"
        f" · mínimo {minimum.width()}×{minimum.height()}",
        f"política H {_enum_name(policy.horizontalPolicy())} · V {_enum_name(policy.verticalPolicy())}",
    ]
    layout = widget.layout()
    if layout is not None:
        m = layout.contentsMargins()
        lines.append(f"márgenes {m.left()} {m.top()} {m.right()} {m.bottom()} · espacio {layout.spacing()}")
    if isinstance(widget, (QLabel, QAbstractButton)) and widget.text():
        lines.append(f"texto «{widget.text()[:MAX_TEXT]}»")
    lines.append(_path(widget, host))
    return "\n".join(lines)


def _hud_style(problems: int) -> str:
    accent = PROBLEM_COLOR if problems else "#22C55E"
    return (
        f"QLabel#{HUD_NAME} {{ background: rgba(15, 23, 42, 235); color: #F8FAFC;"
        f" border: 1px solid #334155; border-left: 4px solid {accent}; border-radius: 6px;"
        " padding: 6px 8px; font-family: Menlo, Consolas, 'Courier New', monospace;"
        " font-size: 12px; }"
    )


class LayoutOverlay(QWidget):
    """Capa transparente sobre una ventana. Es hija de ella y no entra en su layout."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName(OVERLAY_NAME)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self._problems: list[Finding] = []
        self._hovered: QWidget | None = None

        self._hud = QLabel(self)
        self._hud.setObjectName(HUD_NAME)
        self._hud.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._hud.setWordWrap(True)

        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()

    @property
    def problems(self) -> list[Finding]:
        return list(self._problems)

    def refresh(self, hovered: QWidget | None) -> None:
        host = self.parentWidget()
        self.setGeometry(host.rect())
        self._problems = collect_overflow(host)
        self._hovered = hovered if hovered is not None and host.isAncestorOf(hovered) else None
        self._update_hud()
        self.raise_()
        self.update()

    def eventFilter(self, watched, event):  # noqa: N802 - API de Qt
        # La capa sigue el tamaño de la ventana en el mismo cuadro, no en el siguiente refresco.
        if event.type() == QEvent.Resize and watched is self.parentWidget():
            self.setGeometry(watched.rect())
        return False

    def paintEvent(self, _event):  # noqa: N802 - API de Qt
        host = self.parentWidget()
        painter = QPainter(self)
        try:
            for widget in host.findChildren(QWidget):
                if _outlined(widget):
                    painter.setPen(QPen(QColor(LEVEL_COLORS[_depth(widget, host) % len(LEVEL_COLORS)]), 1))
                    painter.drawRect(_rect_in(widget, host))
            for finding in self._problems:
                widget = finding.widget
                if not isValid(widget) or not widget.isVisible():
                    continue
                rect = _rect_in(widget, host)
                painter.fillRect(rect, QColor(239, 68, 68, 50))
                painter.setPen(QPen(QColor(PROBLEM_COLOR), 2))
                painter.drawRect(rect.adjusted(1, 1, -1, -1))
            hovered = self._hovered
            if hovered is not None and isValid(hovered) and hovered.isVisible():
                painter.setPen(QPen(QColor(HOVER_COLOR), 3))
                painter.drawRect(_rect_in(hovered, host).adjusted(1, 1, -1, -1))
        finally:
            painter.end()

    def _update_hud(self) -> None:
        host = self.parentWidget()
        n = len(self._problems)
        if n:
            lines = [f"DEBUG LAYOUT · {n} desborde{'' if n == 1 else 's'}"]
        else:
            lines = ["DEBUG LAYOUT · sin desbordes"]
        lines += [f"· {finding.message[:MAX_TEXT]}" for finding in self._problems[:MAX_LISTED]]
        if n > MAX_LISTED:
            lines.append(f"… y {n - MAX_LISTED} más")
        if self._hovered is not None:
            lines += ["", describe(self._hovered, host)]
        # Una línea arriba a la derecha: en una ventana de cobro la fila de botones
        # de abajo tiene que quedar a la vista. Se expande sólo si hay algo que leer.
        expanded = bool(n or self._hovered is not None)
        width = min(560, max(240, self.width() - 16)) if expanded else 260
        self._hud.setStyleSheet(_hud_style(n))
        self._hud.setText("\n".join(lines))
        self._hud.setFixedWidth(width)
        self._hud.setFixedHeight(self._hud.heightForWidth(width))
        self._hud.move(max(0, self.width() - width - 8), 8)


def _overlay_of(window: QWidget) -> LayoutOverlay | None:
    return window.findChild(LayoutOverlay, OVERLAY_NAME, Qt.FindDirectChildrenOnly)


class LayoutDebugger(QObject):
    """Enciende y apaga el modo DEBUG para toda la aplicación."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._app = app
        self._enabled = False
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.refresh_now)
        app.installEventFilter(self)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        self._enabled = on
        if on:
            self.refresh_now()
            self._timer.start()
            return
        self._timer.stop()
        # Se ocultan también las capas de ventanas escondidas: si no, reaparecerían al mostrarlas.
        for window in self._app.topLevelWidgets():
            overlay = _overlay_of(window)
            if overlay is not None:
                overlay.hide()

    def toggle(self) -> None:
        self.set_enabled(not self._enabled)

    def refresh_now(self) -> None:
        """Pone o actualiza la capa en cada ventana visible."""
        if not self._enabled:
            return
        hovered = QApplication.widgetAt(QCursor.pos())
        if hovered is not None and is_debug_widget(hovered):
            hovered = None
        for window in self._windows():
            overlay = _overlay_of(window)
            if overlay is None:
                overlay = LayoutOverlay(window)
            overlay.show()
            overlay.refresh(hovered)

    def uninstall(self) -> None:
        """Apaga la capa y quita el atajo. En la app dura hasta cerrarla; las pruebas lo usan."""
        self.set_enabled(False)
        self._app.removeEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - API de Qt
        if event.type() == QEvent.KeyPress and event.key() == TOGGLE_KEY and event.modifiers() == TOGGLE_MODIFIERS:
            self.toggle()
            return True
        return False

    def _windows(self) -> list[QWidget]:
        return [
            window
            for window in self._app.topLevelWidgets()
            if window.isVisible() and window.windowType() in (Qt.Window, Qt.Dialog)
        ]


def install(app: QApplication, start_enabled: bool = False) -> LayoutDebugger | None:
    """Instala el modo DEBUG. En el binario compilado no hace nada y devuelve None."""
    if is_frozen():
        return None
    debugger = LayoutDebugger(app)
    debugger.set_enabled(start_enabled or os.environ.get(ENV_VAR) == "1")
    return debugger
