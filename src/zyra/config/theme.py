"""Sistema de diseño: tokens, escalas y breakpoints.

Un solo lugar para colores, espaciado y tipografía. La UI vieja se veía
anticuada no por Qt sino porque cada widget traía su propio QSS con literales
hex: 40 tonos de gris ligeramente distintos, márgenes de 12, 14, 16 y 20 px sin
criterio, y ningún estado :hover consistente.

Aquí todo sale de escalas. Si un valor no está en una escala, no se usa.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

# ─── Color ───────────────────────────────────────────────────────────────
# Marca
BRAND_900 = "#12132e"
BRAND_800 = "#16172e"
BRAND_700 = "#1d1e49"
BRAND_600 = "#2a2c68"
BRAND_500 = "#3a3d8f"

ACCENT_700 = "#7d8c1f"
ACCENT_600 = "#8fa024"
ACCENT_500 = "#a4b72a"
ACCENT_400 = "#b9cc4f"
ACCENT_100 = "#eef3d0"

# Neutros — una sola rampa, del blanco al casi negro.
NEUTRAL_0 = "#ffffff"
NEUTRAL_50 = "#f7f8fb"
NEUTRAL_100 = "#f0f1f5"
NEUTRAL_200 = "#e4e7ef"
NEUTRAL_300 = "#d3d8e4"
NEUTRAL_400 = "#a8b0c2"
NEUTRAL_500 = "#7c8598"
NEUTRAL_600 = "#5a6273"
NEUTRAL_700 = "#3d4351"
NEUTRAL_900 = "#1a1d26"

# Semánticos
SUCCESS = "#17935c"
SUCCESS_BG = "#e6f5ee"
WARNING = "#d98207"
WARNING_BG = "#fdf3e2"
DANGER = "#d8412f"
DANGER_BG = "#fdecea"
INFO = "#2563c7"
INFO_BG = "#e8f0fd"
PURPLE = "#7b4bc4"

# ─── Alias con nombre de rol ─────────────────────────────────────────────
# Lo que usa el resto del código. Cambiar la marca es tocar sólo esto.
COLOR_PRIMARY = BRAND_700
COLOR_ACCENT = ACCENT_500
COLOR_SIDEBAR = BRAND_800
COLOR_BG = NEUTRAL_100
COLOR_BG_SUBTLE = NEUTRAL_50
COLOR_SURFACE = NEUTRAL_0
COLOR_BORDER = NEUTRAL_200
COLOR_BORDER_STRONG = NEUTRAL_300
COLOR_TEXT = NEUTRAL_900
COLOR_TEXT_MUTED = NEUTRAL_500
COLOR_TEXT_INVERSE = NEUTRAL_0
COLOR_WHITE = NEUTRAL_0
COLOR_BLACK = NEUTRAL_900
COLOR_DANGER = DANGER
COLOR_WARNING = WARNING
COLOR_SUCCESS = SUCCESS
COLOR_INFO = INFO
COLOR_PURPLE = PURPLE
COLOR_CARD = COLOR_SURFACE
COLOR_BG_DARK = NEUTRAL_200

#: Series de gráficas, en orden de uso.
CHART_PALETTE = [ACCENT_500, BRAND_500, SUCCESS, WARNING, INFO, PURPLE]
CHART_GRID = NEUTRAL_200
CHART_TICK = NEUTRAL_500


# ─── Espaciado ───────────────────────────────────────────────────────────
# Escala de 4 px. `SPACE[3]` = 12 px.
SPACE = {0: 0, 1: 4, 2: 8, 3: 12, 4: 16, 5: 20, 6: 24, 8: 32, 10: 40, 12: 48}


# ─── Tipografía ──────────────────────────────────────────────────────────
def ui_font_family() -> str:
    """Fuente del sistema: Segoe UI en Windows, San Francisco en Mac."""
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return ".AppleSystemUIFont"
    return "Noto Sans"


FONT_FAMILY = ui_font_family()
FONT_MONO = "Consolas" if sys.platform == "win32" else "SF Mono"

#: Escala tipográfica. Los nombres dicen el rol, no el tamaño.
TEXT_DISPLAY = 34  # el total en la caja
TEXT_H1 = 26  # título de pantalla
TEXT_H2 = 19  # título de sección
TEXT_H3 = 15  # título de tarjeta
TEXT_BODY = 13
TEXT_SMALL = 12
TEXT_CAPTION = 11
TEXT_MICRO = 10  # etiquetas en mayúsculas

WEIGHT_REGULAR = 400
WEIGHT_MEDIUM = 500
WEIGHT_SEMIBOLD = 600
WEIGHT_BOLD = 700
WEIGHT_BLACK = 800


# ─── Forma y elevación ───────────────────────────────────────────────────
RADIUS_SM = 6
RADIUS_MD = 10
RADIUS_LG = 14
RADIUS_FULL = 999

SHADOW_SM = (8, "#0000000d")
SHADOW_MD = (16, "#00000014")
SHADOW_LG = (28, "#0000001f")


# ─── Responsive ──────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Breakpoint:
    """Un tamaño de ventana y lo que la UI hace en él.

    El POS corre lo mismo en una laptop de 13" que en un monitor de 24" con
    pantalla táctil. Sin breakpoints reales, en la laptop las tablas se cortan
    y en el monitor todo queda apretado a la izquierda.
    """

    name: str
    min_width: int
    sidebar_width: int
    sidebar_collapsed: bool
    content_padding: int
    kpi_columns: int


BREAKPOINTS = (
    Breakpoint("compacto", 0, 64, True, SPACE[3], 2),
    Breakpoint("mediano", 1100, 200, False, SPACE[5], 2),
    Breakpoint("amplio", 1400, 240, False, SPACE[6], 4),
    Breakpoint("extra", 1800, 260, False, SPACE[8], 4),
)


def breakpoint_for(width: int) -> Breakpoint:
    """El breakpoint que aplica a un ancho de ventana."""
    current = BREAKPOINTS[0]
    for candidate in BREAKPOINTS:
        if width >= candidate.min_width:
            current = candidate
    return current


# ─── Densidad de tabla ───────────────────────────────────────────────────
ROW_HEIGHT_COMFORTABLE = 44  # táctil
ROW_HEIGHT_COMPACT = 34  # ratón y teclado

#: Alto mínimo de cualquier control en el que se pueda picar con el dedo.
TOUCH_TARGET = 44
