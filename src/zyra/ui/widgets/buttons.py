"""Botones.

El estilo vive en `ui/stylesheet.py`; aquí sólo se fijan las propiedades
dinámicas (`variant`, `size`) que el QSS global lee. Antes cada botón traía su
propio bloque de CSS incrustado.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy

from zyra.config.theme import ACCENT_500, NEUTRAL_0, NEUTRAL_400, TEXT_BODY

VARIANT_PRIMARY = "primary"
VARIANT_SECONDARY = "secondary"
VARIANT_GHOST = "ghost"
VARIANT_DANGER = "danger"
VARIANT_SUCCESS = "success"
VARIANT_DARK = "dark"


class Button(QPushButton):
    """Botón base. `variant` y `size` los resuelve el QSS global."""

    def __init__(
        self,
        text: str = "",
        icon: str = "",
        variant: str = VARIANT_PRIMARY,
        size: str = "md",
        parent=None,
    ):
        label = f"{icon}  {text}".strip() if icon and text else (icon or text)
        super().__init__(label, parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setProperty("variant", variant)
        self.setProperty("size", size)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)


class PrimaryButton(Button):
    def __init__(self, text: str = "", icon: str = "", variant: str = VARIANT_PRIMARY, parent=None):
        super().__init__(text, icon, variant=variant, parent=parent)


class SecondaryButton(Button):
    def __init__(self, text: str = "", icon: str = "", parent=None):
        super().__init__(text, icon, variant=VARIANT_SECONDARY, parent=parent)


class GhostButton(Button):
    def __init__(self, text: str = "", icon: str = "", parent=None):
        super().__init__(text, icon, variant=VARIANT_GHOST, parent=parent)


class DangerButton(Button):
    def __init__(self, text: str = "", icon: str = "", parent=None):
        super().__init__(text, icon, variant=VARIANT_DANGER, parent=parent)


class IconButton(Button):
    """Botón cuadrado de sólo ícono, con tooltip obligatorio.

    Sin tooltip, un botón de puro emoji es una adivinanza.
    """

    def __init__(
        self,
        icon: str,
        tooltip: str,
        variant: str = VARIANT_GHOST,
        size: int = 30,
        parent=None,
    ):
        super().__init__("", icon, variant=variant, size="icon", parent=parent)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        # Tamaño explícito, no por QSS: dentro de una celda de tabla el
        # `min-height`/`max-width` de la hoja global lo dejaba de unos pocos
        # píxeles y el ícono salía como un punto.
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)


class BigActionButton(Button):
    """El botón de COBRAR. Grande a propósito: es el que más se pica."""

    def __init__(self, text: str, shortcut_hint: str = "", parent=None):
        super().__init__(text, variant=VARIANT_PRIMARY, size="lg", parent=parent)
        if shortcut_hint:
            self.setToolTip(f"{text} ({shortcut_hint})")
        self.setMinimumWidth(180)


class NavButton(QPushButton):
    """Ítem de la barra lateral. Se colapsa a sólo ícono en pantallas chicas."""

    def __init__(self, icon_text: str, label: str, parent=None):
        super().__init__(parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self._collapsed = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(0)

        # Marca de sección activa: una barra de acento a la izquierda.
        self._indicator = QLabel()
        self._indicator.setFixedWidth(3)
        self._indicator.setStyleSheet(f"background:{ACCENT_500}; border-radius:1px;")
        self._indicator.setVisible(False)

        self._icon = QLabel(icon_text)
        self._icon.setAlignment(Qt.AlignCenter)
        self._icon.setFixedWidth(44)
        self._icon.setStyleSheet("font-size:17px; background:transparent;")

        self._label = QLabel(label)
        self._label.setStyleSheet(
            f"font-size:{TEXT_BODY}px; font-weight:600; background:transparent;"
        )

        layout.addWidget(self._indicator)
        layout.addWidget(self._icon)
        layout.addWidget(self._label, 1)

        self._apply_state(False)
        self.toggled.connect(self._apply_state)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self._label.setVisible(not collapsed)

    def _apply_state(self, checked: bool) -> None:
        self._indicator.setVisible(checked)
        icon_color = ACCENT_500 if checked else NEUTRAL_400
        text_color = NEUTRAL_0 if checked else "#9aa2b4"
        weight = 700 if checked else 600
        self._icon.setStyleSheet(
            f"font-size:17px; background:transparent; color:{icon_color};"
        )
        self._label.setStyleSheet(
            f"font-size:{TEXT_BODY}px; font-weight:{weight};"
            f" background:transparent; color:{text_color};"
        )
