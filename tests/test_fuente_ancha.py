"""La interfaz con una fuente más ancha que la del sistema, a 543 px de alto.

Segoe UI (Windows) no existe en Mac, así que la prueba usa Verdana como sustituto:
es más ancha y más alta de línea que Segoe, así que lo que cabe con Verdana cabe
con Segoe. Se omite si la máquina no tiene Verdana.
"""

from __future__ import annotations

import pytest

from zyra.ui.debug.dump import DEMO_LOGIN, settle
from zyra.ui.debug.overflow import find_overflow

FUENTE_ANCHA = "Verdana"


@pytest.fixture()
def fuente_ancha(monkeypatch, qapp):
    from PySide6.QtGui import QFontDatabase

    if not QFontDatabase.hasFamily(FUENTE_ANCHA):
        pytest.skip(f"Esta máquina no tiene {FUENTE_ANCHA}")
    from zyra.ui import helpers, stylesheet

    monkeypatch.setattr(stylesheet, "FONT_FAMILY", FUENTE_ANCHA)
    monkeypatch.setattr(helpers, "FONT_FAMILY", FUENTE_ANCHA)
    return FUENTE_ANCHA


def test_secciones_con_fuente_ancha_no_se_cortan(db, qapp, fuente_ancha):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.main_window import MainWindow
    from zyra.ui.sidebar import NAV_ITEMS
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    seed_year(days=365, seed=11)
    auth_service.login(*DEMO_LOGIN)
    window = MainWindow()
    window.showNormal()
    window.show()
    settle(qapp)
    window.resize(1093, 543)
    settle(qapp)

    problemas: list[str] = []
    for indice, item in enumerate(NAV_ITEMS):
        window.navigate(indice)
        settle(qapp)
        tabs = getattr(window.views[indice], "tabs", None)
        for tab in range(tabs.count() if tabs is not None else 1):
            if tabs is not None:
                tabs.setCurrentIndex(tab)
                settle(qapp)
            nombre = item.label if tabs is None else f"{item.label} / {tabs.tabText(tab)}"
            problemas += [f"{nombre}: {p}" for p in find_overflow(window)]
    window.close()
    assert not problemas, "\n".join(problemas)


def test_ventanas_emergentes_con_fuente_ancha_caben_en_543(db, qapp, fuente_ancha):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.debug.scenarios import dialog_scenarios
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    seed_year(days=365, seed=11)
    auth_service.login(*DEMO_LOGIN)
    problemas: list[str] = []
    for nombre, dialogo, pasos in dialog_scenarios():
        dialogo.show()
        settle(qapp)
        problemas += [f"{nombre}: {p}" for p in find_overflow(dialogo)]
        for paso in pasos:
            paso()
            settle(qapp)
            problemas += [f"{nombre} (tras cambiar): {p}" for p in find_overflow(dialogo)]
        if dialogo.height() > 543 or dialogo.width() > 1093:
            problemas.append(f"{nombre}: {dialogo.width()}x{dialogo.height()} excede 1093×543")
        dialogo.close()
    assert not problemas, "\n".join(problemas)
