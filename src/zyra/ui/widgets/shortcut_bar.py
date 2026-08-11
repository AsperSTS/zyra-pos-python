"""Barra de atajos del POS.

La franja de abajo con `F4 Producto común · F12 COBRAR`. Existe porque un
cajero nuevo no se aprende doce teclas de memoria, y tenerlas a la vista es la
diferencia entre usarlas y no usarlas nunca.

Se esconden las que el rol no puede usar: enseñarle "F9 Compras" a un cajero
que no puede registrar mercancía sólo genera intentos fallidos.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy

from zyra.config.shortcuts import Shortcut, allowed_shortcuts
from zyra.config.theme import (
    ACCENT_500,
    BRAND_700,
    NEUTRAL_0,
    NEUTRAL_100,
    NEUTRAL_600,
    RADIUS_SM,
    SPACE,
    TEXT_CAPTION,
    TEXT_MICRO,
)


class ShortcutChip(QFrame):
    """Una tecla y su etiqueta. Se puede picar, para quien usa el ratón."""

    activated = Signal(str)  # la acción

    def __init__(self, shortcut: Shortcut, highlight: bool = False, parent=None):
        super().__init__(parent)
        self.shortcut = shortcut
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(shortcut.hint or shortcut.label)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[2], SPACE[1], SPACE[2], SPACE[1])
        layout.setSpacing(SPACE[2])

        key = QLabel(shortcut.key)
        key.setAlignment(Qt.AlignCenter)
        key.setStyleSheet(
            f"background:{ACCENT_500 if highlight else BRAND_700};"
            f" color:{NEUTRAL_0}; border-radius:4px; padding:2px 6px;"
            f" font-size:{TEXT_MICRO}px; font-weight:800;"
        )
        label = QLabel(shortcut.label)
        label.setStyleSheet(
            f"color:{BRAND_700 if highlight else NEUTRAL_600};"
            f" font-size:{TEXT_CAPTION}px;"
            f" font-weight:{'700' if highlight else '600'};"
        )

        layout.addWidget(key)
        layout.addWidget(label)
        self.setStyleSheet(
            f"QFrame {{ background:{NEUTRAL_100}; border-radius:{RADIUS_SM}px; }}"
            f"QFrame:hover {{ background:#e2e6f0; }}"
        )

    def mousePressEvent(self, event):  # noqa: N802 - API de Qt
        if event.button() == Qt.LeftButton:
            self.activated.emit(self.shortcut.action)
        super().mousePressEvent(event)


class ShortcutBar(QFrame):
    """Franja con los atajos disponibles para el rol actual."""

    activated = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(SPACE[3], SPACE[1], SPACE[3], SPACE[1])
        self._layout.setSpacing(SPACE[2])
        self.refresh()

    def refresh(self) -> None:
        """Reconstruye según los permisos del usuario actual."""
        from zyra.services import auth_service

        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        for shortcut in allowed_shortcuts(auth_service.can):
            # COBRAR se destaca: es el que más se usa.
            chip = ShortcutChip(shortcut, highlight=shortcut.key == "F12")
            chip.activated.connect(self.activated.emit)
            self._layout.addWidget(chip)

        self._layout.addStretch()
