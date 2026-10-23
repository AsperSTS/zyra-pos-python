"""Detector de desbordes: lo que un usuario ve como "se ve roto".

Busca textos cortados, botones cuyo texto no cabe, textos de ayuda recortados y
widgets que se salen de su contenedor. Las tablas y listas con scroll propio no
cuentan: desplazarse dentro de ellas es lo normal.

Lo usan las pruebas de interfaz y el modo DEBUG (`layout.py`), que marca cada
hallazgo en rojo sobre la ventana. Lo que dibuja el propio modo DEBUG se ignora.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractScrollArea,
    QComboBox,
    QLabel,
    QLineEdit,
    QTableWidget,
    QWidget,
)

#: Prefijo del objectName de todo lo que dibuja el modo DEBUG. No es parte de la app.
DEBUG_PREFIX = "debug_layout"

#: Etiquetas que ya se ajustan solas (cifra que se achica, texto con "…").
_SELF_FITTING = {"ElidedLabel"}


@dataclass(frozen=True)
class Finding:
    """Un desborde y el widget que lo muestra, para poder marcarlo en pantalla."""

    message: str
    widget: QWidget


def _shown(widget: QWidget, root: QWidget) -> bool:
    while widget is not None and widget is not root:
        if not widget.isVisible() or widget.objectName().startswith(DEBUG_PREFIX):
            return False
        widget = widget.parentWidget()
    return True


def _in_scroll(widget: QWidget, root: QWidget) -> bool:
    parent = widget.parentWidget()
    while parent is not None and parent is not root:
        if isinstance(parent, QAbstractScrollArea):
            return True
        parent = parent.parentWidget()
    return False


def _layout_widgets(layout) -> list[QWidget]:
    """Los widgets de un layout, también los de los layouts anidados en él."""
    found: list[QWidget] = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            found.append(item.widget())
        elif item.layout() is not None:
            found.extend(_layout_widgets(item.layout()))
    return found


def _nombre(widget: QWidget) -> str:
    """Cómo nombrar un widget en un mensaje: su texto, su nombre o su clase."""
    text = getattr(widget, "text", None)
    if callable(text) and text():
        return text()[:30]
    return widget.objectName() or type(widget).__name__


def collect_overflow(root: QWidget) -> list[Finding]:
    """Todos los desbordes de `root`, cada uno con el widget que lo muestra."""
    findings: list[Finding] = []

    for w in root.findChildren(QLabel):
        if not _shown(w, root) or not w.text() or "<" in w.text() or type(w).__name__ in _SELF_FITTING:
            continue
        if w.pixmap() is not None and not w.pixmap().isNull():
            continue
        rect = w.contentsRect()
        if w.wordWrap():
            if w.heightForWidth(rect.width()) > rect.height() + 2:
                findings.append(Finding(f"texto cortado abajo: «{w.text()[:50]}»", w))
            continue
        if max(w.fontMetrics().horizontalAdvance(line) for line in w.text().split("\n")) > rect.width() + 2:
            findings.append(Finding(f"texto cortado: «{w.text()[:50]}»", w))
        # Un texto al que el layout le quita altura se corta: una cifra de 26 px dentro
        # de una tarjeta baja sale con la mitad de abajo. Se compara con la altura que
        # el propio widget pide (con su relleno). Menos de 4 px de diferencia es
        # redondeo, no un corte.
        missing = w.sizeHint().height() - w.height()
        if missing > 4:
            findings.append(Finding(f"texto apretado en alto (le faltan {missing} px): «{w.text()[:50]}»", w))

    for b in root.findChildren(QAbstractButton):
        if _shown(b, root) and b.text() and b.objectName() != "ChoiceCard" and b.sizeHint().width() > b.width() + 4:
            findings.append(Finding(f"botón no cabe: «{b.text()[:40]}»", b))

    for e in root.findChildren(QLineEdit):
        if not _shown(e, root) or not e.placeholderText() or e.text() or isinstance(e.parentWidget(), QComboBox):
            continue
        if e.fontMetrics().horizontalAdvance(e.placeholderText()) + 28 > e.width() + 2:
            findings.append(Finding(f"ayuda del campo cortada: «{e.placeholderText()[:40]}»", e))

    for w in root.findChildren(QWidget):
        parent = w.parentWidget()
        if parent is None or w.isWindow() or not _shown(w, root) or _in_scroll(w, root):
            continue
        g = w.geometry()
        if g.width() > 0 and g.height() > 0 and (g.right() > parent.width() + 2 or g.bottom() > parent.height() + 2):
            findings.append(Finding(f"{type(w).__name__} se sale de {type(parent).__name__} (hijo {g.width()}×{g.height()} en y={g.y()}; padre {parent.width()}×{parent.height()})", w))

    # Dos hermanos que el mismo layout administra no deberían cruzarse: si lo hacen,
    # el layout no tuvo altura para los dos y uno tapa al otro (una cifra con la
    # línea del indicador encima, por ejemplo).
    for host in root.findChildren(QWidget):
        layout = host.layout()
        if layout is None or not _shown(host, root):
            continue
        kids = [k for k in _layout_widgets(layout) if k.isVisible() and not k.objectName().startswith(DEBUG_PREFIX)]
        for a, b in combinations(kids, 2):
            cruce = a.geometry().intersected(b.geometry())
            if cruce.width() > 2 and cruce.height() > 2:
                findings.append(Finding(f"«{_nombre(a)}» se encima de «{_nombre(b)}»", a))

    for table in root.findChildren(QTableWidget):
        if not _shown(table, root):
            continue
        if table.horizontalScrollBar().maximum() > 0:
            findings.append(Finding("tabla requiere desplazamiento horizontal", table))
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            item = table.horizontalHeaderItem(column)
            if table.isColumnHidden(column) or item is None or not item.text():
                continue
            if header.fontMetrics().horizontalAdvance(item.text()) + 20 > table.columnWidth(column):
                findings.append(Finding(f"encabezado de tabla cortado: «{item.text()}»", table))

    return findings


def find_overflow(root: QWidget) -> list[str]:
    """Los textos de los desbordes, sin repetir: lo que leen las pruebas."""
    return list(dict.fromkeys(f.message for f in collect_overflow(root)))
