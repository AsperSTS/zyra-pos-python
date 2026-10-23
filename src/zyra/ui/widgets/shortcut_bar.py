"""Barra de atajos del POS.

La franja de abajo con `F10 Buscar · Ctrl+P Producto común`. Existe porque un
cajero nuevo no se aprende doce teclas de memoria, y tenerlas a la vista es la
diferencia entre usarlas y no usarlas nunca.

Se esconden las que el rol no puede usar: enseñarle "F7 Entrada" a un cajero
que no puede registrar mercancía sólo genera intentos fallidos.

F12 no sale aquí: ya está escrito en el botón grande de COBRAR, justo arriba.
Repetirlo en la barra la hacía bajar a una segunda fila en pantallas de 1440 px.

**Las fichas no se aplastan.** En la primera versión, doce fichas en una fila
de 1 200 px quedaban cortadas ("Busca", "Produ", "COBR"). Ahora cada ficha
mide lo que su texto necesita y, si no caben, bajan a una segunda fila.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from zyra.config.shortcuts import ACTION_CHECKOUT, Shortcut, allowed_shortcuts
from zyra.config.theme import (
    INK,
    NEUTRAL_100,
    NEUTRAL_200,
    NEUTRAL_600,
    SPACE,
    TEXT_CAPTION,
)
from zyra.ui.responsive import FlowLayout


class ShortcutChip(QWidget):
    """Una tecla y su etiqueta. Se puede picar, para quien usa el ratón."""

    activated = Signal(str)  # la acción

    def __init__(self, shortcut: Shortcut, parent=None):
        super().__init__(parent)
        self.shortcut = shortcut
        self.setObjectName("ShortcutChip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(shortcut.hint or shortcut.label)
        self.setAccessibleName(f"{shortcut.key}: {shortcut.label}")
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[1], SPACE[1], SPACE[2], SPACE[1])
        layout.setSpacing(6)

        key = QLabel(shortcut.key)
        key.setAlignment(Qt.AlignCenter)
        key.setMinimumWidth(30)
        key.setStyleSheet(
            f"background:{INK}; color:#FFFFFF;"
            f" border-radius:6px; padding:2px 6px; font-size:{TEXT_CAPTION}px; font-weight:600;"
        )
        text = QLabel(shortcut.label)
        text.setStyleSheet(
            f"color:{NEUTRAL_600}; font-size:{TEXT_CAPTION}px;"
            " background:transparent;"
        )
        layout.addWidget(key)
        layout.addWidget(text)

        # Con selector de objeto: un `QFrame { ... }` a secas se heredaba a las
        # etiquetas de adentro (QLabel también es un QFrame).
        self.setStyleSheet(
            f"QWidget#ShortcutChip {{ background:{NEUTRAL_100}; border-radius:10px; }}"
            f"QWidget#ShortcutChip:hover {{ background:{NEUTRAL_200}; }}"
        )
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

    def mousePressEvent(self, event):  # noqa: N802 - API de Qt
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.shortcut.action)
        super().mousePressEvent(event)


class ShortcutBar(QWidget):
    """Franja con los atajos disponibles para el rol actual."""

    activated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._flow = FlowLayout(self, margin=0, spacing=6)
        self._flow.setContentsMargins(SPACE[1], SPACE[2], SPACE[1], 0)
        self._built_for: tuple | None = None
        self.refresh()

    def refresh(self) -> None:
        """Reconstruye según los permisos del usuario actual."""
        from zyra.services import auth_service

        shortcuts = [s for s in allowed_shortcuts(auth_service.can) if s.action != ACTION_CHECKOUT]  # COBRAR ya tiene su botón
        signature = tuple((s.action, s.key) for s in shortcuts)
        if signature == self._built_for:
            return  # mismos atajos: reconstruir las fichas cada vez que se entraba a la caja costaba ~100 ms
        self._built_for = signature
        while self._flow.count():
            item = self._flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        for shortcut in shortcuts:
            chip = ShortcutChip(shortcut)
            chip.activated.connect(self.activated.emit)
            self._flow.addWidget(chip)
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - API de Qt
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - API de Qt
        return self._flow.heightForWidth(width)
