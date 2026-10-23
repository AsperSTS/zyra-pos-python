"""Que ninguna tecla quede registrada dos veces.

Con la misma combinación en dos `QShortcut` activos a la vez, Qt no ejecuta
ninguno: la tecla "no hace nada". Pasó con Ctrl+1…4, que cambiaba de sección
en la ventana y de ticket en el POS.
"""

from __future__ import annotations

from collections import Counter

from PySide6.QtGui import QKeySequence

from zyra.config.shortcuts import EXTRA_SHORTCUTS, NAV_SHORTCUTS, SHORTCUTS


def _normalizada(tecla: str) -> str:
    return QKeySequence(tecla).toString()


def test_ninguna_tecla_se_repite_entre_pos_y_navegacion(qapp):
    from zyra.ui.sidebar import NAV_ITEMS

    teclas = [_normalizada(s.key) for s in SHORTCUTS + EXTRA_SHORTCUTS]
    teclas += [_normalizada(item.shortcut) for item in NAV_ITEMS]
    teclas += [_normalizada(key) for key, _section in NAV_SHORTCUTS]

    repetidas = [tecla for tecla, veces in Counter(teclas).items() if veces > 1]
    assert not repetidas, f"Teclas registradas más de una vez: {repetidas}"


def test_todas_las_teclas_son_validas():
    for shortcut in SHORTCUTS + EXTRA_SHORTCUTS:
        assert not QKeySequence(shortcut.key).isEmpty(), shortcut.key


def test_teclas_confirmadas_de_eleventa():
    """Las que la documentación oficial de Eleventa sí fija. No moverlas."""
    from zyra.config.shortcuts import (
        ACTION_CHECKOUT,
        ACTION_COMMON_PRODUCT,
        ACTION_FREE_TICKET,
        ACTION_NEXT_TICKET,
        ACTION_QUANTITY,
        ACTION_SEARCH_PRODUCT,
        key_for,
    )

    assert key_for(ACTION_CHECKOUT) == "F12"
    assert key_for(ACTION_SEARCH_PRODUCT) == "F10"
    assert key_for(ACTION_COMMON_PRODUCT) == "Ctrl+P"
    assert key_for(ACTION_NEXT_TICKET) == "F5"
    assert key_for(ACTION_FREE_TICKET) == "F6"
    assert key_for(ACTION_QUANTITY) == "Ins"
    assert dict(NAV_SHORTCUTS)["F1"] == "Punto de Venta"
    assert dict(NAV_SHORTCUTS)["F2"] == "Créditos"


def test_las_secciones_de_las_teclas_f_existen(qapp):
    from zyra.ui.sidebar import NAV_ITEMS

    etiquetas = {item.label for item in NAV_ITEMS}
    assert {section for _key, section in NAV_SHORTCUTS} <= etiquetas
