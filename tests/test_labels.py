"""Etiquetas y hoja de códigos.

Lo que protegen: que el código de barras sea Code 128 válido (si una barra
sale mal, el lector no lee y la etiqueta no sirve) y que las etiquetas caigan
dentro de la hoja comprada.
"""

from __future__ import annotations

import pytest

from zyra.core.code128 import (
    PATTERNS,
    START_B,
    START_C,
    STOP,
    BarcodeError,
    encode,
    modules,
    total_modules,
)
from zyra.services import auth_service, labels_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.labels_service import LAYOUTS, LabelItem, paginate, summary

# ── Code 128 ─────────────────────────────────────────────────────────────


def test_tabla_de_patrones_completa():
    assert len(PATTERNS) == 107
    assert all(sum(map(int, p)) == 11 for p in PATTERNS[:106])
    assert sum(map(int, PATTERNS[STOP])) == 13


def test_codigo_interno_usa_el_juego_numerico():
    """`5507` → arranque C, 55, 07, verificador, paro."""
    valores = encode("5507")

    assert valores[0] == START_C
    assert valores[1:3] == [55, 7]
    assert valores[3] == (105 + 55 * 1 + 7 * 2) % 103
    assert valores[-1] == STOP


def test_digitos_impares_terminan_en_juego_b():
    valores = encode("12345")

    assert valores[:3] == [START_C, 12, 34]
    assert valores[3:5] == [100, ord("5") - 32]


def test_texto_con_letras_usa_el_juego_b():
    valores = encode("A1")

    assert valores[0] == START_B
    assert valores[1:3] == [ord("A") - 32, ord("1") - 32]


def test_verificador_suma_ponderada_modulo_103():
    """Arranque + suma de (valor × posición), módulo 103.

    PJJ123C en juego B: 104 + 48·1 + 42·2 + 42·3 + 17·4 + 18·5 + 19·6 + 35·7
    = 879 → 879 mod 103 = 55. (Además se verificó leyendo las barras con un
    lector real, zxing, que rechaza un verificador incorrecto.)
    """
    assert encode("PJJ123C")[-2] == 55


def test_modulos_alternan_y_suman_lo_esperado():
    anchos = modules("5507")

    # arranque + 2 símbolos + verificador (11 c/u) + paro (13)
    assert sum(anchos) == 11 * 4 + 13
    assert len(anchos) % 2 == 1  # empieza y termina con barra
    assert total_modules("5507") == sum(anchos) + 20


@pytest.mark.parametrize("malo", ["", "ÑANDÚ", "tab\there"])
def test_rechaza_lo_que_no_cabe(malo):
    with pytest.raises(BarcodeError):
        encode(malo)


# ── Hojas ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("layout", list(LAYOUTS.values()), ids=list(LAYOUTS))
def test_cada_formato_cabe_en_su_hoja(layout):
    assert layout.fits()


def test_posicion_de_la_etiqueta():
    carta = LAYOUTS["carta30"]

    assert carta.position(0) == (4.8, 12.7)
    x, y = carta.position(4)  # renglón 2, columna 2
    assert x == pytest.approx(4.8 + 66.7 + 3.2)
    assert y == pytest.approx(12.7 + 25.4)


def test_paginar():
    assert paginate(list(range(65)), 30) == [list(range(30)), list(range(30, 60)), list(range(60, 65))]
    assert paginate([], 30) == []


def test_resumen():
    items = [LabelItem("5507", "COMAL", 180.0)] * 31 + [LabelItem("2318", "ESCOBA", 75.0)]

    assert summary(items, LAYOUTS["carta30"]) == "2 productos · 32 etiquetas · 2 hojas"
    assert summary(items, LAYOUTS["rollo50x25"]) == "2 productos · 32 etiquetas"
    assert summary(items[:1], None) == "1 producto · 1 hoja"


# ── Qué se imprime ───────────────────────────────────────────────────────


def test_sin_codigo_trae_solo_los_internos(catalog):
    catalog.quick_create("COMAL DE BARRO", 180.0, cost_price=110.0)

    productos = labels_service.products_without_barcode()

    assert [p.name for p in productos] == ["COMAL DE BARRO"]
    assert len(productos[0].display_code) == 4


def test_copias_seguidas_y_con_limite(catalog):
    productos = catalog.list_products()

    items = labels_service.build_items(productos, copies=3)
    assert len(items) == 3 * len(productos)
    assert items[0] == items[1] == items[2]

    assert len(labels_service.build_items(productos[:1], copies=10_000)) == labels_service.MAX_COPIES


def test_el_cajero_no_imprime_codigos(catalog):
    auth_service.create_user("JUANA", "5829", "cajero")
    auth_service.logout()
    auth_service.login("JUANA", "5829")

    with pytest.raises(PermissionDenied):
        labels_service.build_items(catalog.list_products())


# ── PDF ──────────────────────────────────────────────────────────────────


def _paginas(path) -> int:
    from PySide6.QtPdf import QPdfDocument

    documento = QPdfDocument()
    documento.load(str(path))
    return documento.pageCount()


def test_pdf_de_etiquetas_con_las_paginas_esperadas(qapp, tmp_path):
    from zyra.ui import printing

    items = [LabelItem("5507", "CUBETA 10L", 65.0)] * 31
    destino = tmp_path / "etiquetas.pdf"

    paginas = printing.save_labels_pdf(destino, items, LAYOUTS["carta30"])

    assert paginas == 2
    assert _paginas(destino) == 2


def test_hoja_de_codigos_no_repite_copias(qapp, tmp_path):
    from zyra.ui import printing

    items = [LabelItem(f"{1000 + i}", f"PRODUCTO {i}", 10.0) for i in range(13)] * 3
    destino = tmp_path / "hoja.pdf"

    paginas = printing.save_code_sheet_pdf(destino, items, "MI NEGOCIO")

    assert paginas == 2  # 13 productos distintos, 12 por hoja
    assert _paginas(destino) == 2
