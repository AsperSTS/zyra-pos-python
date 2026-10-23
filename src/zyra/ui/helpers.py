"""Helpers de Qt compartidos por widgets y vistas."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QLabel,
    QMessageBox,
    QTableWidgetItem,
    QWidget,
)

from zyra.config.theme import COLOR_BORDER, FONT_FAMILY, SPACE

ALIGN_RIGHT = Qt.AlignRight | Qt.AlignVCenter
ALIGN_CENTER = Qt.AlignCenter


def shadow(widget: QWidget, blur: int = 16, color: str = "#00000012"):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, 3)
    effect.setColor(QColor(color))
    widget.setGraphicsEffect(effect)
    return effect


def darken(hex_color: str, amount: int = 15) -> str:
    """Baja el valor HSV de un color, para estados :hover y :pressed."""
    color = QColor(hex_color)
    if not color.isValid():
        return hex_color
    h, s, v, a = color.getHsv()
    color.setHsv(h, s, max(0, v - amount), a)
    return color.name()


def bold_font(size: int = 10) -> QFont:
    return QFont(FONT_FAMILY, size, QFont.DemiBold)


def cell(
    text: str,
    color: str | None = None,
    bold: bool = False,
    align=None,
    tooltip: str = "",
) -> QTableWidgetItem:
    """Celda de tabla con estilo, en una línea en vez de cuatro."""
    item = QTableWidgetItem(str(text))
    if color:
        item.setForeground(QColor(color))
    if bold:
        item.setFont(bold_font())
    if align is not None:
        item.setTextAlignment(align)
    item.setToolTip(tooltip or str(text))
    return item


def money_cell(
    value: float, color: str | None = None, bold: bool = False
) -> QTableWidgetItem:
    """Celda de dinero: siempre a la derecha, para poder comparar de un vistazo."""
    from zyra.core.formatting import fmt_money

    return cell(fmt_money(value), color=color, bold=bold, align=ALIGN_RIGHT)


def centered(*widgets: QWidget, spacing: int = 4, align_left: bool = False) -> QWidget:
    """Controles centrados verticalmente para meterlos en una celda de tabla.

    Puesto directo con `setCellWidget`, un botón o una insignia se pega arriba
    de la celda: queda más bajo que el texto de su renglón, o se recorta.
    """
    from PySide6.QtWidgets import QHBoxLayout

    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(6, 0, 6, 0)
    layout.setSpacing(spacing)
    for widget in widgets:
        layout.addWidget(widget, 0, Qt.AlignVCenter)
    if align_left:
        layout.addStretch()
    return holder


#: Roles de texto de explicación: siempre con salto de línea. Sin él, un
#: subtítulo largo ensanchaba la ventana o se salía por la derecha ("Para un
#: fiado normal usa 'Anotar fiad"), y pasó en media docena de diálogos.
WRAPPING_ROLES = frozenset({"subtitle", "caption"})


def label(text: str, role: str = "", tone: str = "") -> QLabel:
    """QLabel con las propiedades que lee el QSS global."""
    widget = QLabel(text)
    if role in WRAPPING_ROLES:
        widget.setWordWrap(True)
    if role:
        widget.setProperty("role", role)
    if tone:
        widget.setProperty("tone", tone)
    return widget


def separator(horizontal: bool = True) -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine if horizontal else QFrame.VLine)
    line.setFrameShadow(QFrame.Plain)
    line.setStyleSheet(f"color:{COLOR_BORDER}; background:{COLOR_BORDER};")
    line.setFixedHeight(1) if horizontal else line.setFixedWidth(1)
    return line


def clear_layout(layout) -> None:
    """Quita y destruye todos los widgets de un layout.

    Las vistas reconstruyen sus tarjetas KPI en cada refresco; sin
    `deleteLater()` los widgets viejos quedan vivos y la memoria sube en cada
    tick del timer del dashboard.
    """
    if layout is None:
        return
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def set_margins(layout, size: int = 4) -> None:
    """Márgenes desde la escala de espaciado, no números sueltos."""
    value = SPACE.get(size, size)
    layout.setContentsMargins(value, value, value, value)


# ── Diálogos ─────────────────────────────────────────────────────────────


def confirm(parent: QWidget, title: str, text: str, dangerous: bool = False) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setIcon(QMessageBox.Warning if dangerous else QMessageBox.Question)
    yes = box.addButton("Sí", QMessageBox.YesRole)
    box.addButton("Cancelar", QMessageBox.RejectRole)
    # El default es Cancelar: un Enter de más no debe borrar nada.
    box.setDefaultButton(box.buttons()[-1])
    box.exec()
    return box.clickedButton() is yes


def warn(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.warning(parent, title, text)


def inform(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def error(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.critical(parent, title, text)


def title_label_qss(size: int = 26) -> str:
    from zyra.config.theme import COLOR_PRIMARY

    return f"color:{COLOR_PRIMARY}; font-size:{size}px; font-weight:600;"
