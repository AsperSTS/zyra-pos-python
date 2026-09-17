"""Que ninguna tecla quede registrada dos veces.

Con la misma combinación en dos `QShortcut` activos a la vez, Qt no ejecuta
ninguno: la tecla "no hace nada". Pasó con Ctrl+1…4, que cambiaba de sección
en la ventana y de ticket en el POS.
"""

from __future__ import annotations

from collections import Counter

from PySide6.QtGui import QKeySequence

from zyra.config.shortcuts import EXTRA_SHORTCUTS, SHORTCUTS


def _normalizada(tecla: str) -> str:
    return QKeySequence(tecla).toString()


def test_ninguna_tecla_se_repite_entre_pos_y_navegacion(qapp):
    from zyra.ui.sidebar import NAV_ITEMS

    teclas = [_normalizada(s.key) for s in SHORTCUTS + EXTRA_SHORTCUTS]
    teclas += [_normalizada(item.shortcut) for item in NAV_ITEMS]

    repetidas = [tecla for tecla, veces in Counter(teclas).items() if veces > 1]
    assert not repetidas, f"Teclas registradas más de una vez: {repetidas}"


def test_todas_las_teclas_son_validas():
    for shortcut in SHORTCUTS + EXTRA_SHORTCUTS:
        assert not QKeySequence(shortcut.key).isEmpty(), shortcut.key
