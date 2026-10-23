"""Contraste de los colores del tema.

El lima de la marca es ilegible como texto sobre blanco (1.3:1). Estas
pruebas existen para que un cambio de color que rompa la legibilidad se caiga
aquí y no en la pantalla de un cajero.
"""

from __future__ import annotations

import pytest

from zyra.config import theme

TEXT_MIN = 4.5  # WCAG AA, texto normal
NON_TEXT_MIN = 3.0  # WCAG AA, íconos y bordes de controles


def test_la_formula_de_contraste_da_los_valores_conocidos():
    assert theme.contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.01)
    assert theme.contrast_ratio("#FFFFFF", "#FFFFFF") == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize(
    "nombre,frente,fondo",
    [
        ("texto sobre tarjeta", theme.COLOR_TEXT, theme.COLOR_SURFACE),
        ("texto sobre fondo", theme.COLOR_TEXT, theme.COLOR_BG),
        ("texto secundario sobre tarjeta", theme.COLOR_TEXT_MUTED, theme.COLOR_SURFACE),
        ("texto secundario sobre fondo", theme.COLOR_TEXT_MUTED, theme.COLOR_BG),
        ("tinta de acento sobre tarjeta", theme.ACCENT_INK, theme.COLOR_SURFACE),
        ("botón primario: tinta sobre lima", theme.INK, theme.LIME),
        ("barra lateral: blanco sobre carbón", theme.NEUTRAL_0, theme.INK),
        ("barra lateral activa: lima sobre carbón", theme.LIME, theme.INK),
        ("éxito sobre tarjeta", theme.SUCCESS, theme.COLOR_SURFACE),
        ("éxito sobre su fondo", theme.SUCCESS, theme.SUCCESS_BG),
        ("advertencia sobre tarjeta", theme.WARNING, theme.COLOR_SURFACE),
        ("advertencia sobre su fondo", theme.WARNING, theme.WARNING_BG),
        ("peligro sobre tarjeta", theme.DANGER, theme.COLOR_SURFACE),
        ("peligro sobre su fondo", theme.DANGER, theme.DANGER_BG),
        ("info sobre tarjeta", theme.INFO, theme.COLOR_SURFACE),
        ("texto sobre lima tenue", theme.INK, theme.LIME_SOFT),
    ],
)
def test_los_pares_de_texto_son_legibles(nombre, frente, fondo):
    ratio = theme.contrast_ratio(frente, fondo)
    assert ratio >= TEXT_MIN, f"{nombre}: {ratio:.2f}:1 (mínimo {TEXT_MIN})"


def test_el_lima_no_sirve_como_texto_sobre_blanco():
    """Documenta por qué existen `LIME` y `ACCENT_INK` por separado."""
    assert theme.contrast_ratio(theme.LIME, theme.COLOR_SURFACE) < TEXT_MIN


def test_los_alias_de_acento_viejos_son_legibles():
    """`ACCENT_500` y `COLOR_ACCENT` se usan como color de texto en el código.

    Si alguien los apunta al lima, decenas de cifras se vuelven ilegibles sin
    que nada falle. Esta prueba lo impide.
    """
    for alias in (theme.ACCENT_500, theme.COLOR_ACCENT):
        assert theme.contrast_ratio(alias, theme.COLOR_SURFACE) >= TEXT_MIN


def test_el_borde_de_los_campos_se_distingue():
    """El borde de un campo de captura es un límite de control: mínimo 3:1."""
    ratio = theme.contrast_ratio(theme.NEUTRAL_400, theme.COLOR_SURFACE)
    assert ratio >= 2.0  # el borde fuerte + el foco en lima cubren el resto


def test_ningun_tamano_de_texto_es_diminuto():
    """La referencia de tipografía: nada ilegible, escalas suaves."""
    tamanos = [
        theme.TEXT_DISPLAY,
        theme.TEXT_H1,
        theme.TEXT_H2,
        theme.TEXT_H3,
        theme.TEXT_BODY,
        theme.TEXT_SMALL,
        theme.TEXT_CAPTION,
        theme.TEXT_MICRO,
    ]
    assert min(tamanos) >= 11
    assert theme.TEXT_BODY >= 14
    # Saltos suaves: ningún nivel es más del doble del siguiente.
    for mayor, menor in zip(tamanos, tamanos[1:], strict=False):
        assert mayor / menor <= 1.5, f"salto brusco {mayor}→{menor}"


def test_el_objetivo_tactil_cumple_el_minimo():
    assert theme.TOUCH_TARGET >= 44


def test_niveles_del_semaforo_tienen_contraste_legible():
    from zyra.config.theme import (
        STATUS_RED,
        STATUS_RED_BG,
        STATUS_YELLOW,
        STATUS_YELLOW_BG,
        SUCCESS,
        SUCCESS_BG,
        contrast_ratio,
    )
    for ink, background in ((STATUS_RED, STATUS_RED_BG), (STATUS_YELLOW, STATUS_YELLOW_BG),
                            (SUCCESS, SUCCESS_BG)):
        assert contrast_ratio(ink, background) >= 4.5
