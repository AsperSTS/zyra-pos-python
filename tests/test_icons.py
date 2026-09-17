"""Que cada ícono declarado exista de verdad en la fuente.

Un nombre mal escrito en `ICONS` no truena: dibuja un botón vacío. Esta prueba
convierte ese error silencioso en uno ruidoso.
"""

from __future__ import annotations

import pytest

qtawesome = pytest.importorskip("qtawesome")


@pytest.fixture(scope="module")
def phosphor(qapp):
    qtawesome.icon("ph.x")  # fuerza la carga de la fuente
    return set(qtawesome._instance().charmap["ph"].keys())


def test_cada_icono_existe_en_la_fuente(phosphor):
    from zyra.ui.icons import ICONS

    faltan = {
        semantico: glyph
        for semantico, glyph in ICONS.items()
        if glyph.removeprefix("ph.") not in phosphor
    }
    assert not faltan, f"íconos que no existen en Phosphor: {faltan}"


def test_todos_son_de_la_misma_familia():
    """Mezclar familias de íconos se ve descuidado; Phosphor en todo."""
    from zyra.ui.icons import ICONS

    assert all(glyph.startswith("ph.") for glyph in ICONS.values())


def test_un_icono_desconocido_no_revienta(qapp):
    from zyra.ui.icons import icon

    resultado = icon("esto-no-existe-en-ningun-lado")

    assert resultado.isNull()


def test_un_icono_valido_se_dibuja(qapp):
    from zyra.ui.icons import icon

    assert not icon("cobrar").isNull()


def test_los_insights_usan_nombres_de_icono_validos():
    """Los insights mandan el nombre del ícono, no un emoji.

    Si alguien escribe `icon="📦"` en el servicio, la tarjeta sale vacía: el
    nombre no existe en el catálogo.
    """
    import inspect
    import re

    from zyra.services import insights_service
    from zyra.ui.icons import ICONS

    fuente = inspect.getsource(insights_service)
    usados = set(re.findall(r'icon(?:: str)?\s*=\s*"([^"]*)"', fuente))

    assert usados, "no se encontró ningún ícono en insights_service"
    assert usados <= set(ICONS), f"íconos que no existen: {sorted(usados - set(ICONS))}"
