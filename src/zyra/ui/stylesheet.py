"""Hoja de estilo global de la aplicación.

Un solo QSS aplicado a la QApplication, en vez de `setStyleSheet()` en cada
widget. Eso era lo que hacía que la UI se viera de otra época: cada botón
repetía su propio bloque de CSS, los estados :hover faltaban en la mitad y no
había forma de cambiar nada sin tocar 40 archivos.

Los widgets se estilizan por **clase** (`ZyraCard`, `PrimaryButton`) o por
propiedad dinámica (`variant`, `tone`), no por hoja propia. Cuando se cambia
una propiedad en tiempo de ejecución hay que llamar `repolish(widget)`.
"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from zyra.config.theme import (
    ACCENT_400,
    ACCENT_600,
    ACCENT_700,
    BRAND_600,
    BRAND_700,
    BRAND_800,
    COLOR_ACCENT,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_BORDER_STRONG,
    COLOR_SURFACE,
    COLOR_TEXT,
    COLOR_TEXT_MUTED,
    DANGER,
    DANGER_BG,
    FONT_FAMILY,
    NEUTRAL_50,
    NEUTRAL_100,
    NEUTRAL_200,
    NEUTRAL_300,
    NEUTRAL_400,
    NEUTRAL_600,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    SUCCESS,
    SUCCESS_BG,
    TEXT_BODY,
    TEXT_CAPTION,
    TEXT_MICRO,
    TEXT_SMALL,
    TOUCH_TARGET,
    WARNING,
    WARNING_BG,
)


def repolish(widget: QWidget) -> None:
    """Vuelve a aplicar el estilo tras cambiar una propiedad dinámica.

    Qt no reevalúa los selectores por propiedad solo; sin esto, cambiar
    `variant` no se ve hasta que el widget se repinta por otra razón.
    """
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def build_stylesheet() -> str:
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
    background: {BRAND_800};
    color: #ffffff;
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 6px 10px;
    font-size: {TEXT_SMALL}px;
}}

/* ═══ Superficies ════════════════════════════════════════════════════ */
QFrame#ZyraCard {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_LG}px;
}}

QFrame#ZyraPanel {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_MD}px;
}}

QFrame#ZyraCard QLabel,
QFrame#ZyraPanel QLabel {{
    background: transparent;
    border: none;
}}

QFrame[role="separator"] {{
    background: {COLOR_BORDER};
    max-height: 1px;
    border: none;
}}

/* ═══ Texto ══════════════════════════════════════════════════════════ */
QLabel[role="title"] {{
    font-size: 26px;
    font-weight: 800;
    color: {BRAND_700};
}}
QLabel[role="subtitle"] {{
    font-size: {TEXT_BODY}px;
    color: {COLOR_TEXT_MUTED};
}}
QLabel[role="section"] {{
    font-size: 15px;
    font-weight: 700;
    color: {BRAND_700};
}}
QLabel[role="caption"] {{
    font-size: {TEXT_CAPTION}px;
    color: {COLOR_TEXT_MUTED};
}}
QLabel[role="overline"] {{
    font-size: {TEXT_MICRO}px;
    font-weight: 700;
    color: {COLOR_TEXT_MUTED};
    letter-spacing: 1px;
}}
QLabel[role="metric"] {{
    font-size: 28px;
    font-weight: 800;
    color: {BRAND_700};
}}
QLabel[role="total"] {{
    font-size: 34px;
    font-weight: 800;
    color: {BRAND_700};
}}
QLabel[tone="success"] {{ color: {SUCCESS}; }}
QLabel[tone="warning"] {{ color: {WARNING}; }}
QLabel[tone="danger"]  {{ color: {DANGER}; }}
QLabel[tone="muted"]   {{ color: {COLOR_TEXT_MUTED}; }}

/* ═══ Botones ════════════════════════════════════════════════════════ */
QPushButton {{
    min-height: {TOUCH_TARGET - 8}px;
    padding: 0 18px;
    border-radius: {RADIUS_SM}px;
    font-size: {TEXT_BODY}px;
    font-weight: 600;
    border: 1px solid transparent;
}}

QPushButton[variant="primary"] {{
    background: {COLOR_ACCENT};
    color: #ffffff;
}}
QPushButton[variant="primary"]:hover  {{ background: {ACCENT_600}; }}
QPushButton[variant="primary"]:pressed {{ background: {ACCENT_700}; }}

QPushButton[variant="secondary"] {{
    background: {COLOR_SURFACE};
    color: {BRAND_700};
    border: 1px solid {COLOR_BORDER_STRONG};
}}
QPushButton[variant="secondary"]:hover {{
    background: {NEUTRAL_50};
    border-color: {NEUTRAL_400};
}}
QPushButton[variant="secondary"]:pressed {{ background: {NEUTRAL_100}; }}

QPushButton[variant="ghost"] {{
    background: transparent;
    color: {NEUTRAL_600};
    padding: 0 10px;
}}
QPushButton[variant="ghost"]:hover {{
    background: {NEUTRAL_100};
    color: {BRAND_700};
}}

QPushButton[variant="danger"] {{ background: {DANGER}; color: #ffffff; }}
QPushButton[variant="danger"]:hover {{ background: #b93222; }}

QPushButton[variant="success"] {{ background: {SUCCESS}; color: #ffffff; }}
QPushButton[variant="success"]:hover {{ background: #12784a; }}

QPushButton[variant="dark"] {{ background: {BRAND_700}; color: #ffffff; }}
QPushButton[variant="dark"]:hover {{ background: {BRAND_600}; }}

QPushButton:disabled {{
    background: {NEUTRAL_200};
    color: {NEUTRAL_400};
    border-color: transparent;
}}

QPushButton[size="lg"] {{ min-height: 52px; font-size: 15px; font-weight: 700; }}
QPushButton[size="sm"] {{ min-height: 30px; padding: 0 10px; font-size: {TEXT_SMALL}px; }}
QPushButton[size="icon"] {{ min-height: 32px; max-width: 34px; padding: 0; }}

/* ═══ Entradas ═══════════════════════════════════════════════════════ */
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox, QTextEdit {{
    min-height: {TOUCH_TARGET - 8}px;
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: {RADIUS_SM}px;
    padding: 0 12px;
    selection-background-color: {ACCENT_400};
    selection-color: #ffffff;
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
    border: 2px solid {COLOR_ACCENT};
    padding: 0 11px;
}}
QLineEdit:disabled, QComboBox:disabled {{
    background: {NEUTRAL_100};
    color: {NEUTRAL_400};
}}
QLineEdit[state="error"] {{ border: 2px solid {DANGER}; padding: 0 11px; }}
QLineEdit::placeholder {{ color: {NEUTRAL_400}; }}

QLineEdit[role="scan"] {{
    font-size: 16px;
    font-weight: 600;
    min-height: 50px;
}}
QLineEdit[role="money"] {{
    font-size: 20px;
    font-weight: 700;
    min-height: 50px;
}}
QLineEdit[role="pin"] {{
    font-size: 28px;
    font-weight: 700;
    min-height: 56px;
    letter-spacing: 12px;
}}

QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid {NEUTRAL_600};
    margin-right: 10px;
}}
QComboBox QAbstractItemView {{
    background: {COLOR_SURFACE};
    border: 1px solid {COLOR_BORDER_STRONG};
    border-radius: {RADIUS_SM}px;
    padding: 4px;
    outline: none;
    selection-background-color: {ACCENT_400};
    selection-color: #ffffff;
}}

/* ═══ Tablas ═════════════════════════════════════════════════════════ */
QTableWidget, QTableView {{
    background: {COLOR_SURFACE};
    alternate-background-color: {NEUTRAL_50};
    border: none;
    gridline-color: transparent;
    outline: none;
    selection-background-color: {SUCCESS_BG};
    selection-color: {COLOR_TEXT};
}}
QTableWidget::item, QTableView::item {{
    padding: 8px 10px;
    border: none;
    border-bottom: 1px solid {NEUTRAL_100};
}}
QTableWidget::item:selected, QTableView::item:selected {{
    background: {ACCENT_400};
    color: #ffffff;
}}
QHeaderView::section {{
    background: {NEUTRAL_50};
    color: {COLOR_TEXT_MUTED};
    font-size: {TEXT_MICRO}px;
    font-weight: 700;
    letter-spacing: 0.6px;
    border: none;
    border-bottom: 1px solid {COLOR_BORDER};
    padding: 10px;
}}
QHeaderView::section:first {{ border-top-left-radius: {RADIUS_MD}px; }}
QHeaderView::section:last  {{ border-top-right-radius: {RADIUS_MD}px; }}
QTableCornerButton::section {{ background: {NEUTRAL_50}; border: none; }}

/* ═══ Pestañas ═══════════════════════════════════════════════════════ */
QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{
    background: {NEUTRAL_200};
    color: {NEUTRAL_600};
    padding: 10px 20px;
    margin-right: 4px;
    border-top-left-radius: {RADIUS_SM}px;
    border-top-right-radius: {RADIUS_SM}px;
    font-weight: 600;
    min-width: 90px;
}}
QTabBar::tab:selected {{ background: {BRAND_700}; color: #ffffff; }}
QTabBar::tab:hover:!selected {{ background: {NEUTRAL_300}; }}
/* Un carrito con artículos se marca para que no se cobre el ticket
   equivocado al cambiar de cliente. */
QTabBar::tab[busy="true"] {{ background: {ACCENT_400}; color: #ffffff; }}

/* ═══ Barras de desplazamiento ═══════════════════════════════════════ */
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {NEUTRAL_300}; border-radius: 5px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: {NEUTRAL_400}; }}
QScrollBar:horizontal {{
    background: transparent; height: 10px; margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {NEUTRAL_300}; border-radius: 5px; min-width: 30px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}

/* ═══ Barra lateral ══════════════════════════════════════════════════ */
QFrame#Sidebar {{ background: {BRAND_800}; border: none; }}
QFrame#SidebarLogo {{ background: {BRAND_700}; border: none; }}

QPushButton#NavButton {{
    background: transparent;
    border: none;
    border-radius: 0;
    text-align: left;
    padding: 0;
    min-height: 46px;
}}
QPushButton#NavButton:hover  {{ background: rgba(255,255,255,0.06); }}
QPushButton#NavButton:checked {{ background: rgba(164,183,42,0.16); }}

/* ═══ Insignias ══════════════════════════════════════════════════════ */
QLabel[badge="success"] {{
    background: {SUCCESS_BG}; color: {SUCCESS};
    border-radius: {RADIUS_SM}px; padding: 3px 9px;
    font-size: {TEXT_CAPTION}px; font-weight: 700;
}}
QLabel[badge="warning"] {{
    background: {WARNING_BG}; color: {WARNING};
    border-radius: {RADIUS_SM}px; padding: 3px 9px;
    font-size: {TEXT_CAPTION}px; font-weight: 700;
}}
QLabel[badge="danger"] {{
    background: {DANGER_BG}; color: {DANGER};
    border-radius: {RADIUS_SM}px; padding: 3px 9px;
    font-size: {TEXT_CAPTION}px; font-weight: 700;
}}
QLabel[badge="neutral"] {{
    background: {NEUTRAL_100}; color: {NEUTRAL_600};
    border-radius: {RADIUS_SM}px; padding: 3px 9px;
    font-size: {TEXT_CAPTION}px; font-weight: 700;
}}

/* ═══ Varios ═════════════════════════════════════════════════════════ */
QSplitter::handle {{ background: {COLOR_BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 18px; height: 18px;
    border: 2px solid {NEUTRAL_400};
    border-radius: 4px;
    background: {COLOR_SURFACE};
}}
QCheckBox::indicator:checked {{
    background: {COLOR_ACCENT};
    border-color: {COLOR_ACCENT};
}}

QRadioButton::indicator {{
    width: 18px; height: 18px;
    border: 2px solid {NEUTRAL_400};
    border-radius: 9px;
    background: {COLOR_SURFACE};
}}
QRadioButton::indicator:checked {{
    border: 6px solid {COLOR_ACCENT};
    background: {COLOR_SURFACE};
}}

QProgressBar {{
    border: none; border-radius: 4px;
    background: {NEUTRAL_200}; height: 8px; text-align: center;
}}
QProgressBar::chunk {{ background: {COLOR_ACCENT}; border-radius: 4px; }}
"""
