"""Sistema de diseño: tokens, escalas y breakpoints.

## Dirección visual

**Carbón casi negro + verde lima**, sobre superficies claras. Viene de la
referencia de diseño del dueño del producto (`Agency/resources/diseño-que-me-
gusta.jpeg`): navegación oscura, un solo acento vivo, tarjetas blancas
redondeadas y botones tipo píldora.

## La regla que más importa de este archivo

**El lima es para rellenos, nunca para texto sobre fondo claro.** `#C6F135`
sobre blanco tiene un contraste de 1.3:1 — es ilegible. Por eso hay dos
tokens distintos:

| Token | Uso | Contraste |
|---|---|---|
| `LIME` | Fondo de botones, pestaña activa, barra resaltada | Texto `INK` encima: 13.6:1 |
| `ACCENT_INK` | Texto e íconos "de acento" sobre blanco | 7.1:1 sobre blanco |

Los alias viejos (`ACCENT_500`, `COLOR_ACCENT`) apuntan a `ACCENT_INK` a
propósito: en el código existente se usan como color de texto, y apuntarlos al
lima habría dejado decenas de números ilegibles sin que nada fallara.

`tests/test_theme.py` verifica los contrastes. Si alguien cambia un color y
rompe la legibilidad, la prueba se cae.

Todo sale de escalas: si un valor no está en una escala, no se usa.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

# ─── Color base ──────────────────────────────────────────────────────────
# Carbón: la "tinta" de la marca. Casi negro, no negro puro: el negro puro con
# blanco puro vibra en pantallas baratas.
INK = "#17181B"
INK_800 = "#1F2125"
INK_700 = "#2A2D33"
INK_600 = "#3A3E46"

# Lima: el único acento vivo. Sólo para rellenos.
LIME = "#C6F135"
LIME_HOVER = "#B5E021"
LIME_PRESSED = "#A2CB12"
LIME_SOFT = "#F1FBD2"  # fondo tenue de algo "positivo/activo"

# Tinta de acento: verde oscuro legible sobre blanco, de la misma familia.
ACCENT_INK = "#3F6212"

# Neutros: una sola rampa, del blanco al carbón.
NEUTRAL_0 = "#FFFFFF"
NEUTRAL_50 = "#F7F7F8"
NEUTRAL_100 = "#EFEFF1"
NEUTRAL_200 = "#E3E4E8"
NEUTRAL_300 = "#D1D3D9"
NEUTRAL_400 = "#A2A6B0"
# Texto secundario. Es el gris más claro que pasa 4.5:1 sobre el fondo de la
# app; el anterior (#7C8598) daba 3.9:1 y era el color de todos los subtítulos.
NEUTRAL_500 = "#676B78"
NEUTRAL_600 = "#555A66"
NEUTRAL_700 = "#3A3E46"
NEUTRAL_900 = INK

# Semánticos. Cada uno con su tinta legible y su fondo tenue.
SUCCESS = "#137A3A"
SUCCESS_BG = "#E7F6EC"
WARNING = "#B45309"
WARNING_BG = "#FDF1E2"
DANGER = "#C2410C"
DANGER_BG = "#FDECE4"
# Semáforo de atención: texto con contraste sobre el fondo del nivel.
STATUS_RED = "#B91C1C"
STATUS_RED_BG = "#FEE2E2"
STATUS_YELLOW = "#854D0E"
STATUS_YELLOW_BG = "#FEF9C3"
INFO = "#1D4ED8"
INFO_BG = "#E8EFFD"
PURPLE = "#6D28D9"

# ─── Alias con nombre de rol ─────────────────────────────────────────────
# Lo que usa el resto del código.
COLOR_PRIMARY = INK
COLOR_ACCENT = ACCENT_INK
COLOR_ACCENT_FILL = LIME
COLOR_SIDEBAR = INK
COLOR_BG = "#F2F2F4"
COLOR_BG_SUBTLE = NEUTRAL_50
COLOR_SURFACE = NEUTRAL_0
COLOR_BORDER = NEUTRAL_200
COLOR_BORDER_STRONG = NEUTRAL_300
COLOR_TEXT = INK
COLOR_TEXT_MUTED = NEUTRAL_500
COLOR_TEXT_INVERSE = NEUTRAL_0
COLOR_WHITE = NEUTRAL_0
COLOR_BLACK = INK
COLOR_DANGER = DANGER
COLOR_WARNING = WARNING
COLOR_SUCCESS = SUCCESS
COLOR_INFO = INFO
COLOR_PURPLE = PURPLE
COLOR_CARD = COLOR_SURFACE
COLOR_BG_DARK = NEUTRAL_200

# Compatibilidad con los nombres de la versión anterior del tema.
BRAND_900 = INK
BRAND_800 = INK
BRAND_700 = INK
BRAND_600 = INK_700
BRAND_500 = INK_600
ACCENT_700 = LIME_PRESSED
ACCENT_600 = LIME_HOVER
ACCENT_500 = ACCENT_INK  # texto de acento: NO es el lima (ver arriba)
ACCENT_400 = LIME
ACCENT_100 = LIME_SOFT

# ─── Gráficas ────────────────────────────────────────────────────────────
#: La serie principal en carbón y la resaltada en lima, como la referencia de
#: dashboard: el ojo va directo a la barra distinta (efecto Von Restorff).
CHART_PRIMARY = INK
CHART_HIGHLIGHT = LIME
CHART_MUTED = NEUTRAL_300
#: Barras "de fondo" de una serie. 3.4:1 sobre blanco: la guía pide 3:1 para
#: elementos gráficos con significado. El gris claro anterior daba 1.5:1.
CHART_BAR = "#878C96"
#: Para series múltiples. Nunca se distingue una serie sólo por color: también
#: van etiquetas directas.
CHART_PALETTE = [INK, "#7C8B2E", NEUTRAL_400, "#4B6BFB", "#E07A3F", PURPLE]
CHART_GRID = NEUTRAL_200
CHART_TICK = NEUTRAL_500


# ─── Espaciado ───────────────────────────────────────────────────────────
# Escala de 4 px. `SPACE[3]` = 12 px.
SPACE = {0: 0, 1: 4, 2: 8, 3: 12, 4: 16, 5: 20, 6: 24, 8: 32, 10: 40, 12: 48}


# ─── Tipografía ──────────────────────────────────────────────────────────
def ui_font_family() -> str:
    """Fuente del sistema: Segoe UI en Windows, San Francisco en Mac.

    No se incrusta una tipografía propia: habría que empaquetar los TTF con
    Nuitka y cuidar su licencia, a cambio de poco. Las del sistema son
    legibles y el usuario ya está acostumbrado a ellas.
    """
    if sys.platform == "win32":
        return "Segoe UI"
    if sys.platform == "darwin":
        return ".AppleSystemUIFont"
    return "Noto Sans"


FONT_FAMILY = ui_font_family()
FONT_MONO = "Consolas" if sys.platform == "win32" else "SF Mono"

#: Escala tipográfica. Transiciones suaves entre niveles (≈1.15–1.33×), sin
#: saltos bruscos: la referencia de tipografía marca como mala práctica un
#: título de 26 px con subtítulo de 11 px. Nada baja de 11 px, y 11 px sólo
#: para etiquetas en MAYÚSCULAS.
TEXT_DISPLAY = 32  # el total a cobrar, la cifra principal del dashboard
TEXT_H1 = 24  # título de pantalla
TEXT_H2 = 18  # título de sección
TEXT_H3 = 16  # título de tarjeta
TEXT_BODY = 14
TEXT_SMALL = 13
TEXT_CAPTION = 12
TEXT_MICRO = 11  # etiquetas en mayúsculas

# Pesos de letra. Política: 400 para texto corrido, ayudas, errores y valores de
# fila; 600 sólo para títulos, cifras clave, encabezados, botones y navegación.
# Nada de 700 ni 800: se leía pesado y ya no distinguía lo importante. Lo vigila
# tests/test_ui_pesos.py.
WEIGHT_REGULAR = 400
WEIGHT_SEMIBOLD = 600


# ─── Íconos ──────────────────────────────────────────────────────────────
ICON_SM = 16
ICON_MD = 20
ICON_LG = 24


# ─── Forma y elevación ───────────────────────────────────────────────────
RADIUS_SM = 8
RADIUS_MD = 12
RADIUS_LG = 18
RADIUS_FULL = 999

SHADOW_SM = (8, "#0000000a")
SHADOW_MD = (18, "#00000010")
SHADOW_LG = (32, "#0000001a")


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
    Breakpoint("compacto", 0, 72, True, SPACE[4], 2),
    Breakpoint("mediano", 1100, 208, False, SPACE[5], 2),
    Breakpoint("amplio", 1400, 232, False, SPACE[6], 4),
    Breakpoint("extra", 1800, 248, False, SPACE[8], 4),
)


#: Alto de ventana por debajo del cual la barra lateral se compacta. Con el
#: alto normal pide ~648 px; compactada, ~520 (cabe en 1366×768 maximizada).
SIDEBAR_COMPACT_BELOW = 660


def breakpoint_for(width: int) -> Breakpoint:
    """El breakpoint que aplica a un ancho de ventana."""
    current = BREAKPOINTS[0]
    for candidate in BREAKPOINTS:
        if width >= candidate.min_width:
            current = candidate
    return current


# ─── Densidad de tabla ───────────────────────────────────────────────────
ROW_HEIGHT_COMFORTABLE = 48  # táctil
ROW_HEIGHT_COMPACT = 40  # ratón y teclado

#: Alto mínimo de cualquier control en el que se pueda picar con el dedo.
#: 44 px es el mínimo de las guías de accesibilidad; en una caja con pantalla
#: táctil y prisa, quedarse abajo se traduce en toques fallidos.
TOUCH_TARGET = 44


# ─── Contraste ───────────────────────────────────────────────────────────


def relative_luminance(hex_color: str) -> float:
    """Luminancia relativa WCAG 2.x de un color `#RRGGBB`."""
    value = hex_color.lstrip("#")[:6]
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]

    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(foreground: str, background: str) -> float:
    """Razón de contraste WCAG entre dos colores. 4.5 es el mínimo para texto."""
    light = max(relative_luminance(foreground), relative_luminance(background))
    dark = min(relative_luminance(foreground), relative_luminance(background))
    return (light + 0.05) / (dark + 0.05)
