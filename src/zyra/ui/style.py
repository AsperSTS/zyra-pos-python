"""Paleta y hoja de estilo globales."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

from zyra.config.theme import (
    COLOR_ACCENT,
    COLOR_BG,
    COLOR_BORDER,
    COLOR_SURFACE,
    COLOR_TEXT,
    NEUTRAL_50,
)
from zyra.ui.stylesheet import build_stylesheet


def apply_palette(app) -> None:
    """Paleta base + hoja de estilo.

    La paleta cubre lo que el QSS no alcanza (menús nativos, tooltips del
    sistema, colores de selección por defecto).
    """
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(COLOR_BG))
    palette.setColor(QPalette.WindowText, QColor(COLOR_TEXT))
    palette.setColor(QPalette.Base, QColor(COLOR_SURFACE))
    palette.setColor(QPalette.AlternateBase, QColor(NEUTRAL_50))
    palette.setColor(QPalette.Text, QColor(COLOR_TEXT))
    palette.setColor(QPalette.Button, QColor(COLOR_SURFACE))
    palette.setColor(QPalette.ButtonText, QColor(COLOR_TEXT))
    palette.setColor(QPalette.Highlight, QColor(COLOR_ACCENT))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.Mid, QColor(COLOR_BORDER))
    palette.setColor(QPalette.ToolTipBase, QColor(COLOR_SURFACE))
    palette.setColor(QPalette.ToolTipText, QColor(COLOR_TEXT))
    app.setPalette(palette)

    app.setStyleSheet(build_stylesheet())
