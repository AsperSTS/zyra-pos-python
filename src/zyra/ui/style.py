"""Paleta y hoja de estilo globales."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QDialog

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
    _install_dialog_sizing(app)


class _DialogGrowsWithContent(QObject):
    """Que ninguna ventana emergente apriete su contenido.

    Casi todos los diálogos fijan `setMinimumWidth(...)`. Con eso Qt deja de
    imponer el **alto** mínimo que pide el contenido: cuando aparecía un aviso
    ("Ganas $25 por pieza", "Los PIN no coinciden") la ventana no crecía y los
    campos se enciman. Este filtro, en cada reacomodo, sube el alto mínimo al
    que el contenido necesita; el ancho que cada diálogo eligió se respeta.
    """

    def eventFilter(self, watched, event):  # noqa: N802 - API de Qt
        if event.type() == QEvent.LayoutRequest and isinstance(watched, QDialog):
            layout = watched.layout()
            if layout is not None:
                # El alto *cómodo*, no el mínimo: al mínimo los campos se tocan.
                needed = layout.totalSizeHint().height()
                if needed > 0 and watched.minimumHeight() != needed:
                    watched.setMinimumHeight(needed)
        return False


_sizing_filter: _DialogGrowsWithContent | None = None


def _install_dialog_sizing(app) -> None:
    global _sizing_filter
    if _sizing_filter is None:
        _sizing_filter = _DialogGrowsWithContent()
        app.installEventFilter(_sizing_filter)
