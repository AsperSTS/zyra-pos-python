"""Hoja de estilo global de la aplicación.

Un solo QSS aplicado a la QApplication, en vez de `setStyleSheet()` en cada
widget. Los widgets se estilizan por **clase** (`ZyraCard`) o por propiedad
dinámica (`variant`, `tone`, `badge`), no por hoja propia. Cuando se cambia una
propiedad en tiempo de ejecución hay que llamar `repolish(widget)`.

## Las flechas de combos y fechas

La versión anterior dibujaba la flecha del combo con el truco de CSS de bordes
transparentes. **En Qt ese truco no funciona**: salía como una comilla `'`
junto a cada selector de la app. Aquí la flecha es un SVG real que se escribe
una vez a una carpeta temporal y se referencia desde el QSS.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtWidgets import QWidget

from zyra.config.theme import (
    ACCENT_INK,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_BORDER_STRONG,
    COLOR_SURFACE,
    COLOR_TEXT,
    COLOR_TEXT_MUTED,
    DANGER,
    DANGER_BG,
    FONT_FAMILY,
    INFO,
    INFO_BG,
    INK,
    INK_700,
    INK_800,
    LIME,
    LIME_HOVER,
    LIME_PRESSED,
    LIME_SOFT,
    NEUTRAL_50,
    NEUTRAL_100,
    NEUTRAL_200,
    NEUTRAL_300,
    NEUTRAL_400,
    NEUTRAL_500,
    NEUTRAL_600,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    SUCCESS,
    SUCCESS_BG,
    TEXT_BODY,
    TEXT_CAPTION,
    TEXT_DISPLAY,
    TEXT_H1,
    TEXT_H2,
    TEXT_H3,
    TEXT_MICRO,
    TEXT_SMALL,
    TOUCH_TARGET,
    WARNING,
    WARNING_BG,
)

_CHEVRON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
    'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2.4" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<polyline points="6 9 12 15 18 9"/></svg>'
)
_CHECK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" '
    'viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="3.2" '
    'stroke-linecap="round" stroke-linejoin="round">'
    '<polyline points="5 12.5 10 17.5 19 7"/></svg>'
)


def _asset(name: str, svg: str) -> str:
    """Escribe un SVG a la carpeta temporal y devuelve la ruta para QSS.

    `as_posix()`: en Windows la ruta trae `\\`, y dentro de `url()` en QSS las
    barras invertidas se interpretan como escapes.
    """
    folder = Path(tempfile.gettempdir()) / "zyra-ui"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if not path.exists() or path.read_text(encoding="utf-8") != svg:
        path.write_text(svg, encoding="utf-8")
    return path.as_posix()


def repolish(widget: QWidget) -> None:
    """Vuelve a aplicar el estilo tras cambiar una propiedad dinámica.

    Qt no reevalúa los selectores por propiedad solo; sin esto, cambiar
    `variant` no se ve hasta que el widget se repinta por otra razón.
    """
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


#: Superficies cuyo QSS pone `QLabel { background: transparent }`. Esa regla
#: (id + dos tipos) le gana a `QLabel[badge=...]` (atributo + tipo): sin repetir
#: la insignia con el mismo prefijo, dentro de una tarjeta salía sin fondo.
_BADGE_SCOPES = ("", "QFrame#ZyraCard ", "QFrame#ZyraPanel ", "QFrame#ZyraSoft ", "QFrame#ZyraCardHero ")


def _badge_rules() -> str:
    tones = {
        "success": (SUCCESS_BG, SUCCESS),
        "warning": (WARNING_BG, WARNING),
        "danger": (DANGER_BG, DANGER),
        "info": (INFO_BG, INFO),
        "neutral": (NEUTRAL_100, NEUTRAL_600),
        "lime": (LIME, INK),
    }
    base = ",\n".join(f"{scope}QLabel[badge]" for scope in _BADGE_SCOPES)
    rules = [
        f"{base} {{\n    border-radius: 11px;\n    padding: 2px 10px;\n"
        f"    font-size: {TEXT_CAPTION}px;\n    font-weight: 600;\n}}"
    ]
    for tone, (background, color) in tones.items():
        selectors = ", ".join(f'{scope}QLabel[badge="{tone}"]' for scope in _BADGE_SCOPES)
        rules.append(f"{selectors} {{ background: {background}; color: {color}; }}")
    return "\n".join(rules)


def build_stylesheet() -> str:
    chevron = _asset("chevron-down.svg", _CHEVRON_SVG.format(color=NEUTRAL_600))
    check = _asset("check.svg", _CHECK_SVG.format(color=INK))

    return f"""
/* ═══ Base ═══════════════════════════════════════════════════════════ */
QWidget {{
    font-family: "{FONT_FAMILY}";
    font-size: {TEXT_BODY}px;
    color: {COLOR_TEXT};
}}

QMainWindow, QDialog {{
    background: {COLOR_BG};
}}

QToolTip {{
    background: {INK};
    color: #ffffff;
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 6px 10px;
    font-size: {TEXT_CAPTION}px;
}}

/* ═══ Superficies ════════════════════════════════════════════════════ */
QFrame#ZyraCard {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_LG}px;
}}
/* La tarjeta que destaca (Von Restorff): una sola por pantalla. */
QFrame#ZyraCardHero {{
    background: {INK};
    border: 1px solid {INK};
    border-radius: {RADIUS_LG}px;
}}
QFrame#ZyraCardHero QLabel {{ color: #ffffff; background: transparent; }}

QFrame#ZyraPanel {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_MD}px;
}}
QFrame#ZyraSoft {{
    background: {NEUTRAL_50};
    border: 1px solid {NEUTRAL_100};
    border-radius: {RADIUS_MD}px;
}}

QFrame#ZyraCard QLabel,
QFrame#ZyraPanel QLabel,
QFrame#ZyraSoft QLabel {{
    background: transparent;
    border: none;
}}

/* ═══ Texto ══════════════════════════════════════════════════════════ */
QLabel[role="display"] {{ font-size: {TEXT_DISPLAY}px; font-weight: 600; color: {INK}; }}
QLabel[role="title"] {{ font-size: {TEXT_H1}px; font-weight: 600; color: {INK}; }}
QLabel[role="subtitle"] {{ font-size: {TEXT_BODY}px; color: {COLOR_TEXT_MUTED}; }}
QLabel[role="section"] {{ font-size: {TEXT_H3}px; font-weight: 600; color: {INK}; }}
QLabel[role="h2"] {{ font-size: {TEXT_H2}px; font-weight: 600; color: {INK}; }}
QLabel[role="body"] {{ font-size: {TEXT_BODY}px; color: {COLOR_TEXT}; }}
QLabel[role="caption"] {{ font-size: {TEXT_CAPTION}px; color: {COLOR_TEXT_MUTED}; }}
QLabel[role="overline"] {{
    font-size: {TEXT_MICRO}px;
    font-weight: 600;
    color: {COLOR_TEXT_MUTED};
    letter-spacing: 0.8px;
}}
QLabel[role="metric"] {{ font-size: 26px; font-weight: 600; color: {INK}; }}
QLabel[role="total"] {{ font-size: {TEXT_DISPLAY}px; font-weight: 600; color: {INK}; }}
QLabel[tone="success"] {{ color: {SUCCESS}; }}
QLabel[tone="warning"] {{ color: {WARNING}; }}
QLabel[tone="danger"]  {{ color: {DANGER}; }}
QLabel[tone="muted"]   {{ color: {COLOR_TEXT_MUTED}; }}
QLabel[tone="accent"]  {{ color: {ACCENT_INK}; }}

/* ═══ Botones ════════════════════════════════════════════════════════ */
/* Píldoras, como la referencia de diseño. Alto mínimo táctil: en una caja
   con prisa, un botón chico se traduce en toques fallidos. */
QPushButton {{
    min-height: {TOUCH_TARGET - 4}px;
    padding: 0 18px;
    border-radius: {RADIUS_FULL}px;
    font-size: {TEXT_BODY}px;
    font-weight: 600;
    border: 1px solid transparent;
}}
QPushButton:focus {{ outline: none; }}

QPushButton[variant="primary"] {{ background: {LIME}; color: {INK}; }}
QPushButton[variant="primary"]:hover  {{ background: {LIME_HOVER}; }}
QPushButton[variant="primary"]:pressed {{ background: {LIME_PRESSED}; }}
QPushButton[variant="primary"]:focus {{ border: 2px solid {INK}; }}

QPushButton[variant="dark"] {{ background: {INK}; color: #ffffff; }}
QPushButton[variant="dark"]:hover {{ background: {INK_700}; }}
QPushButton[variant="dark"]:pressed {{ background: {INK_800}; }}
QPushButton[variant="dark"]:focus {{ border: 2px solid {LIME}; }}

QPushButton[variant="secondary"] {{
    background: {COLOR_SURFACE};
    color: {INK};
    border: 1px solid {COLOR_BORDER_STRONG};
}}
QPushButton[variant="secondary"]:hover {{ background: {NEUTRAL_50}; border-color: {NEUTRAL_400}; }}
QPushButton[variant="secondary"]:pressed {{ background: {NEUTRAL_100}; }}
QPushButton[variant="secondary"]:focus {{ border: 2px solid {INK}; }}

QPushButton[variant="ghost"] {{
    background: transparent;
    color: {NEUTRAL_600};
    padding: 0 12px;
}}
QPushButton[variant="ghost"]:hover {{ background: {NEUTRAL_100}; color: {INK}; }}
QPushButton[variant="ghost"]:focus {{ border: 2px solid {NEUTRAL_300}; }}

QPushButton[variant="danger"] {{ background: {DANGER}; color: #ffffff; }}
QPushButton[variant="danger"]:hover {{ background: #A8380A; }}
QPushButton[variant="danger"]:focus {{ border: 2px solid {INK}; }}

QPushButton[variant="danger-soft"] {{ background: {DANGER_BG}; color: {DANGER}; }}
QPushButton[variant="danger-soft"]:hover {{ background: #FBD9CB; }}

QPushButton[variant="success"] {{ background: {SUCCESS}; color: #ffffff; }}
QPushButton[variant="success"]:hover {{ background: #0F6630; }}
QPushButton[variant="success"]:focus {{ border: 2px solid {INK}; }}

QPushButton:disabled {{
    background: {NEUTRAL_100};
    color: {NEUTRAL_400};
    border-color: transparent;
}}

QPushButton[size="lg"] {{ min-height: 56px; font-size: {TEXT_H3}px; font-weight: 600; padding: 0 28px; }}
QPushButton[size="sm"] {{ min-height: 32px; padding: 0 12px; font-size: {TEXT_SMALL}px; }}
/* El tamaño de IconButton lo fija el widget: con min-height aquí, dentro de
   una celda de 48 px el botón crecía y salía recortado. */
QPushButton[size="icon"] {{ min-height: 0px; min-width: 0px; padding: 0; }}

/* Chips de selección: forma de pago, período, denominaciones. */
QPushButton[chip="true"] {{
    background: {COLOR_SURFACE};
    color: {INK};
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: {RADIUS_FULL}px;
    padding: 0 16px;
    font-weight: 600;
}}
QPushButton[chip="true"]:hover {{ border-color: {INK}; }}
QPushButton[chip="true"]:checked {{
    background: {INK};
    color: #ffffff;
    border-color: {INK};
}}
QPushButton[chip="true"]:focus {{ border: 2px solid {INK}; }}

/* Opción grande del asistente de bienvenida: una tarjeta que se pica. */
QPushButton#ChoiceCard {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_LG}px;
    padding: 0;
    text-align: left;
}}
QPushButton#ChoiceCard:hover {{ border-color: {INK}; background: {NEUTRAL_50}; }}
QPushButton#ChoiceCard:focus {{ border: 2px solid {INK}; }}
QPushButton#ChoiceCard QLabel {{ background: transparent; }}

/* Barra de pasos del asistente. */
QFrame#StepDone {{ background: {INK}; border-radius: 3px; }}
QFrame#StepTodo {{ background: {NEUTRAL_200}; border-radius: 3px; }}

/* ═══ Control segmentado (Hoy / Semana / Mes / Año) ══════════════════ */
QFrame#Segmented {{
    background: {NEUTRAL_100};
    border: 1px solid {NEUTRAL_200};
    border-radius: {RADIUS_MD}px;
}}
QFrame#Segmented QPushButton {{
    background: transparent;
    color: {NEUTRAL_600};
    border: 2px solid transparent;
    min-height: 36px;
    padding: 2px 14px;
    border-radius: {RADIUS_MD}px;
    font-weight: 600;
}}
QFrame#Segmented QPushButton:hover {{ color: {INK}; }}
QFrame#Segmented QPushButton:checked {{ background: {INK}; color: #ffffff; }}
QFrame#Segmented QPushButton:focus {{ border: 2px solid {LIME}; }}

/* ═══ Entradas ═══════════════════════════════════════════════════════ */
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox, QTextEdit {{
    min-height: {TOUCH_TARGET - 4}px;
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: {RADIUS_MD}px;
    padding: 0 12px;
    selection-background-color: {LIME};
    selection-color: {INK};
}}
QLineEdit:hover, QComboBox:hover, QDateEdit:hover, QSpinBox:hover {{
    border-color: {NEUTRAL_400};
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
    border: 2px solid {INK};
    padding: 0 11px;
}}
QLineEdit:disabled, QComboBox:disabled, QLineEdit:read-only {{
    background: {NEUTRAL_50};
    color: {NEUTRAL_500};
}}
QLineEdit[state="error"] {{ border: 2px solid {DANGER}; padding: 0 11px; }}

QLineEdit[role="scan"] {{
    font-size: {TEXT_H3}px;
    min-height: 52px;
    border-radius: {RADIUS_FULL}px;
    padding: 0 20px;
    background: {COLOR_SURFACE};
}}
QLineEdit[role="scan"]:focus {{ border: 2px solid {INK}; padding: 0 19px; }}
QLineEdit[role="money"] {{
    font-size: 20px;
    min-height: 52px;
}}
QLineEdit[role="pin"] {{
    font-size: 28px;
    min-height: 56px;
    letter-spacing: 12px;
}}

QComboBox {{ padding-right: 32px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 28px;
    border: none;
}}
QComboBox::down-arrow {{ image: url({chevron}); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
    outline: none;
    selection-background-color: {LIME_SOFT};
    selection-color: {INK};
}}

QDateEdit {{ padding-right: 32px; }}
QDateEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 28px;
    border: none;
}}
QDateEdit::down-arrow {{ image: url({chevron}); width: 14px; height: 14px; }}

QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}

QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {INK}; }}
QCalendarWidget QToolButton {{ color: #ffffff; background: transparent; }}
QCalendarWidget QAbstractItemView:enabled {{
    selection-background-color: {LIME};
    selection-color: {INK};
}}

/* ═══ Tablas ═════════════════════════════════════════════════════════ */
QTableWidget, QTableView {{
    background: {COLOR_SURFACE};
    alternate-background-color: {NEUTRAL_50};
    border: none;
    gridline-color: transparent;
    outline: none;
    selection-background-color: {LIME_SOFT};
    selection-color: {INK};
}}
QTableWidget::item, QTableView::item {{
    padding: 8px 12px;
    border: none;
    border-bottom: 1px solid {NEUTRAL_100};
}}
QTableWidget::item:selected, QTableView::item:selected {{
    background: {LIME_SOFT};
    color: {INK};
}}
QHeaderView::section {{
    background: {COLOR_SURFACE};
    color: {COLOR_TEXT_MUTED};
    font-size: {TEXT_MICRO}px;
    font-weight: 600;
    letter-spacing: 0.6px;
    border: none;
    border-bottom: 1px solid {COLOR_BORDER};
    padding: 10px 12px;
}}
QTableCornerButton::section {{ background: {COLOR_SURFACE}; border: none; }}

/* ═══ Pestañas ═══════════════════════════════════════════════════════ */
QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{
    background: transparent;
    color: {NEUTRAL_600};
    padding: 10px 18px;
    margin-right: 6px;
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: 18px;
    font-weight: 600;
    min-width: 72px;
}}
QTabBar::tab:selected {{ background: {INK}; color: #ffffff; border-color: {INK}; }}
QTabBar::tab:hover:!selected {{ background: {NEUTRAL_100}; color: {INK}; }}

/* ═══ Barras de desplazamiento ═══════════════════════════════════════ */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {NEUTRAL_300}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {NEUTRAL_400}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {NEUTRAL_300}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}

/* ═══ Barra lateral ══════════════════════════════════════════════════ */
QFrame#Sidebar {{ background: {INK}; border: none; }}

QPushButton#NavButton {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_MD}px;
    text-align: left;
    padding: 0 12px;
    min-height: 44px;
    color: #B9BCC4;
    font-weight: 600;
}}
QPushButton#NavButton[compact="true"] {{ min-height: 36px; }}
QPushButton#NavButton:hover {{ background: {INK_700}; color: #ffffff; }}
QPushButton#NavButton:checked {{ background: {LIME}; color: {INK}; font-weight: 600; }}
QPushButton#NavButton:focus {{ border: 2px solid {LIME}; }}
QPushButton#NavButton:checked:focus {{ border: 2px solid #ffffff; }}

/* Campo numérico dentro de una celda de tabla: el alto táctil de 40 px no
   cabe en un renglón de 48 con su padding, y salía recortado. */
QAbstractSpinBox[compact="true"] {{
    min-height: 30px;
    max-height: 30px;
    padding: 0 6px;
}}

/* ═══ Insignias ══════════════════════════════════════════════════════ */
{_badge_rules()}
QLabel[badge="dark"]    {{ background: {INK}; color: #ffffff; }}

/* ═══ Varios ═════════════════════════════════════════════════════════ */
QSplitter::handle {{ background: transparent; }}

QCheckBox {{ spacing: 10px; }}
QCheckBox::indicator {{
    width: 20px; height: 20px;
    border: 2px solid {NEUTRAL_400};
    border-radius: 6px;
    background: {COLOR_SURFACE};
}}
QCheckBox::indicator:hover {{ border-color: {INK}; }}
QCheckBox::indicator:checked {{
    background: {LIME};
    border-color: {INK};
    image: url({check});
}}

QRadioButton {{ spacing: 10px; }}
QRadioButton::indicator {{
    width: 18px; height: 18px;
    border: 2px solid {NEUTRAL_400};
    border-radius: 11px;
    background: {COLOR_SURFACE};
}}
/* Mismo grosor de borde que sin marcar: con 6 px la caja crecía a 30 px y el
   radio de 11 ya no la redondeaba (salía un cuadro). El punto va en gradiente. */
QRadioButton::indicator:checked {{
    border: 2px solid {INK};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
        stop:0 {INK}, stop:0.5 {INK}, stop:0.56 {COLOR_SURFACE}, stop:1 {COLOR_SURFACE});
}}

QProgressBar {{
    border: none; border-radius: 5px;
    background: {NEUTRAL_100}; max-height: 10px; min-height: 10px; text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{ background: {INK}; border-radius: 5px; }}
QProgressBar[tone="lime"]::chunk {{ background: {LIME}; }}
QProgressBar[tone="danger"]::chunk {{ background: {DANGER}; }}

QMessageBox {{ background: {COLOR_SURFACE}; }}
QMessageBox QLabel {{ font-size: {TEXT_BODY}px; }}
"""

