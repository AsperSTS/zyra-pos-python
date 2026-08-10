"""Normalización de texto: lo que mantiene el catálogo homogéneo."""

from __future__ import annotations

import pytest

from zyra.core import text


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("coca cola", "COCA COLA"),
        ("  Coca   Cola  ", "COCA COLA"),
        ("azúcar morena", "AZÚCAR MORENA"),
        ("", ""),
        (None, ""),
    ],
)
def test_upper_normaliza_espacios_y_mayusculas(entrada, esperado):
    assert text.upper(entrada) == esperado


def test_upper_conserva_los_acentos():
    """En un ticket, "AZUCAR" sin acento se ve mal."""
    assert text.upper("azúcar") == "AZÚCAR"


def test_search_key_quita_acentos():
    """Para que escribir "azucar" encuentre "AZÚCAR"."""
    assert text.search_key("azúcar") == text.search_key("AZUCAR") == "AZUCAR"


@pytest.mark.parametrize(
    "a,b",
    [
        ("Coca Cola", "COCA COLA"),
        ("azúcar", "AZUCAR"),
        ("  jabón  ", "JABON"),
        ("Piñata", "PINATA"),
    ],
)
def test_similar_ignora_acentos_y_mayusculas(a, b):
    assert text.similar(a, b)


def test_similar_distingue_productos_distintos():
    assert not text.similar("COCA COLA 600ML", "COCA COLA 2L")


@pytest.mark.parametrize(
    "entrada,esperado",
    [
        ("7501 0553 1234", "750105531234"),
        ("7501-0553-1234", "750105531234"),
        ("  7501055 ", "7501055"),
        ("", ""),
    ],
)
def test_normalize_barcode_quita_espacios_y_guiones(entrada, esperado):
    """Los lectores mandan espacios y la gente escribe guiones a mano."""
    assert text.normalize_barcode(entrada) == esperado


def test_title_respeta_las_preposiciones():
    assert text.title("CAJA DE CHOCOLATES") == "Caja de Chocolates"
    assert text.title("PAN CON MANTEQUILLA") == "Pan con Mantequilla"


def test_clean_no_grita():
    """Las notas se guardan tal cual: mayúsculas se leerían como un grito."""
    assert text.clean("  el cliente   pidió factura ") == "el cliente pidió factura"
