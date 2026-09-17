"""Botones.

El estilo vive en `ui/stylesheet.py`; aquí sólo se fijan las propiedades que el
QSS lee (`variant`, `size`, `chip`) y el ícono.

## El botón "fantasma"

En Gastos y en el dashboard había botones que salían transparentes, como
deshabilitados. La causa: se llamaba `PrimaryButton("Registrar", "＋",
COLOR_DANGER)` — un **color** en el lugar de la **variante**. `variant="#d8412f"`
no coincide con ninguna regla del QSS, así que el botón se quedaba sin estilo.

Ahora una variante desconocida cae en `primary` y lo avisa en el log. Un error
de programación no debe verse como un botón roto en la caja.

## Íconos

`icon` recibe un nombre semántico de `zyra.ui.icons` ("cobrar", "borrar"). Si
recibe algo que no está en el registro (por ejemplo un emoji de código viejo),
se antepone al texto para no perderlo, pero `tests/test_ui_sin_emojis.py`
impide que vuelva a entrar código así.
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QPushButton, QSizePolicy

from zyra.config.theme import ICON_MD, ICON_SM, INK
from zyra.ui.icons import ICONS
from zyra.ui.icons import icon as make_icon

VARIANT_PRIMARY = "primary"
VARIANT_DARK = "dark"
VARIANT_SECONDARY = "secondary"
VARIANT_GHOST = "ghost"
VARIANT_DANGER = "danger"
VARIANT_DANGER_SOFT = "danger-soft"
VARIANT_SUCCESS = "success"

VARIANTS = {
    VARIANT_PRIMARY,
    VARIANT_DARK,
    VARIANT_SECONDARY,
    VARIANT_GHOST,
    VARIANT_DANGER,
    VARIANT_DANGER_SOFT,
    VARIANT_SUCCESS,
}

#: Color del ícono según la variante, para que contraste con el fondo.
_ICON_COLOR = {
    VARIANT_PRIMARY: INK,
    VARIANT_DARK: "#FFFFFF",
    VARIANT_SECONDARY: INK,
    VARIANT_GHOST: "#555A66",
    VARIANT_DANGER: "#FFFFFF",
    VARIANT_DANGER_SOFT: "#C2410C",
    VARIANT_SUCCESS: "#FFFFFF",
}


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
        if variant not in VARIANTS:
            logger.warning(
                f"Variante de botón desconocida {variant!r} en {text!r}; "
                "se usa 'primary'. ¿Se pasó un color en vez de una variante?"
            )
            variant = VARIANT_PRIMARY

        label = text
        if icon and icon not in ICONS:
            # Compatibilidad: un ícono que no es del registro va como texto.
            label = f"{icon}  {text}".strip()

        super().__init__(label, parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setProperty("variant", variant)
        self.setProperty("size", size)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        if text:
            self.setAccessibleName(text)

        if icon in ICONS:
            self.setIcon(make_icon(icon, _ICON_COLOR[variant]))
            side = ICON_SM if size == "sm" else ICON_MD
            self.setIconSize(QSize(side, side))


class PrimaryButton(Button):
    def __init__(
        self, text: str = "", icon: str = "", variant: str = VARIANT_PRIMARY, parent=None
    ):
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
    """Botón cuadrado de sólo ícono, con descripción obligatoria.

    Sin descripción, un botón de puro ícono es una adivinanza para quien lo ve
    por primera vez, y un botón mudo para un lector de pantalla.
    """

    def __init__(
        self,
        icon: str,
        tooltip: str,
        variant: str = VARIANT_GHOST,
        size: int = 36,
        parent=None,
    ):
        super().__init__("", icon, variant=variant, size="icon", parent=parent)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        # Tamaño explícito, no por QSS: dentro de una celda de tabla el
        # `min-height`/`max-width` de la hoja global lo dejaba de unos pocos
        # píxeles y el ícono salía como un punto.
        self._side = size
        self.setFixedSize(size, size)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def event(self, event):
        handled = super().event(event)
        # La hoja de estilos se aplica al pulir el widget, después del
        # constructor, y su `min-height` global de 40 px pisaba el tamaño.
        if event.type() == QEvent.Polish:
            self.setFixedSize(self._side, self._side)
        return handled


class BigActionButton(Button):
    """El botón de COBRAR. Grande a propósito: es el que más se pica (Fitts)."""

    def __init__(self, text: str, shortcut_hint: str = "", icon: str = "cobrar", parent=None):
        label = f"{text}   {shortcut_hint}" if shortcut_hint else text
        super().__init__(label, icon, variant=VARIANT_PRIMARY, size="lg", parent=parent)
        if shortcut_hint:
            self.setToolTip(f"{text} ({shortcut_hint})")
        self.setAccessibleName(text)
        self.setMinimumWidth(220)


class ChipButton(QPushButton):
    """Opción seleccionable en forma de píldora: forma de pago, montos rápidos."""

    def __init__(self, text: str, icon: str = "", checkable: bool = True, parent=None):
        super().__init__(text, parent)
        self.setProperty("chip", "true")
        self.setCheckable(checkable)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setMinimumHeight(44)
        self.setAccessibleName(text)
        self._icon_name = icon
        if icon in ICONS:
            self.setIcon(make_icon(icon, INK))
            self.setIconSize(QSize(ICON_MD, ICON_MD))
        self.toggled.connect(self._sync_icon)

    def _sync_icon(self, checked: bool) -> None:
        """El ícono se vuelve blanco cuando la píldora queda seleccionada (fondo oscuro)."""
        if self._icon_name in ICONS:
            self.setIcon(make_icon(self._icon_name, "#FFFFFF" if checked else INK))


class NavButton(QPushButton):
    """Ítem de la barra lateral. Se colapsa a sólo ícono en pantallas chicas.

    El estado activo es un relleno lima con texto carbón, como la referencia de
    diseño: se identifica de un vistazo sin depender sólo del color, porque
    cambia también el peso de la letra y el fondo completo.
    """

    def __init__(self, icon_name: str, label: str, parent=None):
        super().__init__(label, parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(QCursor(Qt.PointingHandCursor))
        self.setAccessibleName(label)
        self._label = label
        self._icon_name = icon_name
        self.setIconSize(QSize(ICON_MD, ICON_MD))
        self._apply_icon(False)
        self.toggled.connect(self._apply_icon)

    def _apply_icon(self, checked: bool) -> None:
        color = INK if checked else "#B9BCC4"
        self.setIcon(make_icon(self._icon_name, color))

    def set_collapsed(self, collapsed: bool) -> None:
        self.setText("" if collapsed else self._label)
        self.setToolTip(self._label if collapsed else "")

