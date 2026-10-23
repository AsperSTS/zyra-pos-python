"""Pantallas en su estado más vacío y con datos extremos: nada se corta ni se encima.

1.3: una base recién creada, sin ventas, productos ni gastos (lo primero que ve un
cliente nuevo). 1.4: nombres larguísimos y montos de millones, que son los que más
rompen un layout. Se revisan todas las secciones y pestañas en dos tamaños.
"""

from __future__ import annotations

import pytest

from zyra.ui.debug.dump import settle
from zyra.ui.debug.overflow import find_overflow

TAMANOS = [(1093, 543), (1280, 720)]

NOMBRE_LARGO = "ARTÍCULO CON UN NOMBRE MUY LARGO PARA PROBAR QUE NO SE SALGA DE SU CELDA NI DE SU TARJETA"


def _recorrer(window, qapp) -> list[str]:
    from zyra.ui.sidebar import NAV_ITEMS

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
    return problemas


def _ventana(qapp, width: int, height: int):
    from zyra.ui.main_window import MainWindow
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    window = MainWindow()
    window.showNormal()
    window.show()
    settle(qapp)
    window.resize(width, height)
    settle(qapp)
    return window


@pytest.mark.parametrize("width,height", TAMANOS)
def test_base_recien_creada_no_se_desborda(as_admin, qapp, width, height):
    window = _ventana(qapp, width, height)
    problemas = _recorrer(window, qapp)
    window.close()
    assert not problemas, "\n".join(problemas)


@pytest.mark.parametrize("width,height", TAMANOS)
def test_montos_de_millones_y_nombres_largos_no_se_cortan(as_admin, qapp, width, height):
    from zyra.services import catalog_service, expenses_service

    catalog_service.create_product({
        "barcode": "7501000000019",
        "name": NOMBRE_LARGO,
        "sale_price": 1234567.89,
        "cost_price": 987654.32,
        "stock": 3,
        "stock_min": 1,
    })
    expenses_service.add_expense("RENTA ANUAL DEL LOCAL COMERCIAL CON CONTRATO LARGO", 1234567.89, "Renta")

    window = _ventana(qapp, width, height)
    problemas = _recorrer(window, qapp)
    window.close()
    assert not problemas, "\n".join(problemas)
