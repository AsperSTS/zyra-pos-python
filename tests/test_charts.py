"""Las etiquetas de la gráfica caben después de cambiar el tamaño de ventana."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize("width,height", [(320, 170), (480, 210), (900, 380)])
def test_etiquetas_de_grafica_visibles_tras_redimensionar(qapp, width, height):
    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    canvas = MplCanvas()
    canvas.resize(900, 380)
    canvas.show()
    labels = [f"{hour}h" for hour in range(8, 24)]
    draw_bars(canvas, labels, [float(index + 1) for index in range(16)], [False] * 16)
    canvas.resize(width, height)
    for _ in range(4):
        qapp.processEvents()
    canvas.draw()
    renderer = canvas.get_renderer()
    axes = canvas.fig.axes[0]
    low, high = axes.get_ylim()
    # El localizador también devuelve ticks fuera del rango; matplotlib
    # no los dibuja y no deben contarse como textos visibles.
    y_labels = [label for value, label in zip(axes.get_yticks(), axes.get_yticklabels(), strict=True) if low <= value <= high]
    ticks = axes.get_xticklabels() + y_labels + axes.texts
    bounds = canvas.fig.bbox
    for tick in ticks:
        rect = tick.get_window_extent(renderer)
        assert rect.x0 >= bounds.x0 and rect.x1 <= bounds.x1, tick.get_text()
        assert rect.y0 >= bounds.y0 and rect.y1 <= bounds.y1, tick.get_text()
    visible = [tick.get_window_extent(renderer) for tick in axes.get_xticklabels()]
    assert all(left.x1 < right.x0 for left, right in zip(visible, visible[1:], strict=False))
    canvas.close()


def _visible_text_rects(canvas):
    renderer = canvas.get_renderer()
    return [(text, text.get_window_extent(renderer))
            for text in canvas.fig.axes[0].texts if text.get_visible() and text.get_text()]


@pytest.mark.parametrize("values", [[-36, -100, -5], [-36, 0, 100]])
@pytest.mark.parametrize("width,height", [(320, 170), (900, 380)])
def test_devoluciones_negativas_visibles_sin_recortes(qapp, values, width, height):
    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    canvas = MplCanvas()
    canvas.resize(width, height)
    canvas.show()
    draw_bars(canvas, ["Lun", "Mar", "Mié"], values, [False, False, True])
    qapp.processEvents()
    canvas.draw()
    axes = canvas.fig.axes[0]
    low, high = axes.get_ylim()
    assert low < min(values) and high > max(0, *values)
    assert [bar.get_height() for bar in axes.patches] == values
    assert "-$36.00" in canvas.accessibleDescription()
    texts = _visible_text_rects(canvas)
    assert len(texts) >= 2
    for index, (text, rect) in enumerate(texts):
        assert canvas.fig.bbox.contains(rect.x0, rect.y0), text.get_text()
        assert canvas.fig.bbox.contains(rect.x1, rect.y1), text.get_text()
        assert all(not rect.overlaps(other) for _, other in texts[index + 1:])
    canvas.close()


@pytest.mark.parametrize("width,height", [(240, 100), (320, 170), (480, 210), (900, 380)])
def test_importes_directos_sin_recortes_ni_superposicion(qapp, width, height):
    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    canvas = MplCanvas()
    canvas.resize(width, height)
    canvas.show()
    values = [950_000 + i * 900 for i in range(30)]
    draw_bars(canvas, [str(i + 1) for i in range(30)], values, [i == 29 for i in range(30)])
    qapp.processEvents()
    canvas.draw()
    texts = _visible_text_rects(canvas)
    assert len(texts) >= 2
    assert canvas._value_labels[-1].get_visible()
    bounds = canvas.fig.bbox
    for index, (text, rect) in enumerate(texts):
        assert bounds.contains(rect.x0, rect.y0) and bounds.contains(rect.x1, rect.y1), text.get_text()
        assert all(not rect.overlaps(other) for _, other in texts[index + 1:])
    canvas.close()


def test_importes_recuperan_espacio_al_ampliar_y_acceso_con_teclado(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    canvas = MplCanvas()
    canvas.resize(240, 150)
    canvas.show()
    values = [10_000 + i for i in range(12)]
    draw_bars(canvas, [f"Mes {i + 1}" for i in range(12)], values, [False] * 12)
    qapp.processEvents()
    canvas.draw()
    narrow_count = len(_visible_text_rects(canvas))
    canvas.resize(1200, 380)
    qapp.processEvents()
    canvas.draw()
    assert len(_visible_text_rects(canvas)) > narrow_count
    assert len(_visible_text_rects(canvas)) == len(values)
    QTest.keyClick(canvas, Qt.Key_Home)
    for index in range(len(values)):
        assert canvas.accessibleDescription() == f"Mes {index + 1}: ${values[index]:,.2f}"
        bars = canvas.fig.axes[0].patches
        assert bars[index].get_linewidth() > 0
        assert all(bar.get_linewidth() == 0 for position, bar in enumerate(bars) if position != index)
        QTest.keyClick(canvas, Qt.Key_Right)
    QTest.keyClick(canvas, Qt.Key_End)
    assert canvas._selected_bar == 11
    draw_bars(canvas, [], [], [])
    assert canvas.toolTip() == ""
    assert canvas._selected_bar is None
    QTest.keyClick(canvas, Qt.Key_Right)
    assert canvas._selected_bar is None
    canvas.close()


@pytest.mark.parametrize("width,height", [(180, 80), (220, 120), (320, 200)])
def test_dona_sin_textos_superpuestos(qapp, width, height):
    from zyra.ui.widgets.charts import MplCanvas, draw_donut

    canvas = MplCanvas()
    canvas.resize(width, height)
    canvas.show()
    draw_donut(canvas, [900_000, 500_000, 400_000, 11_000])
    qapp.processEvents()
    canvas.draw()
    texts = _visible_text_rects(canvas)
    bounds = canvas.fig.bbox
    for index, (text, rect) in enumerate(texts):
        assert bounds.contains(rect.x0, rect.y0) and bounds.contains(rect.x1, rect.y1), text.get_text()
        assert all(not rect.overlaps(other) for _, other in texts[index + 1:]), text.get_text()
    assert canvas._donut_total.get_visible()
    canvas.close()


def test_series_inconsistente_da_error_claro(qapp):
    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    canvas = MplCanvas()
    with pytest.raises(ValueError, match="misma longitud"):
        draw_bars(canvas, ["Lun"], [1, 2], [True, False])
    canvas.close()


def test_raton_y_refresco_conservan_el_importe_seleccionado(qapp, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QToolTip

    from zyra.ui.widgets.charts import MplCanvas, draw_bars

    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda _point, text, _widget: shown.append(text))
    canvas = MplCanvas()
    canvas.resize(320, 170)
    canvas.show()
    labels = ["Lun", "Mar", "Mié"]
    draw_bars(canvas, labels, [10, 12.34, 20], [False] * 3)
    canvas._hover_bar(SimpleNamespace(inaxes=canvas.fig.axes[0], xdata=1.1))
    assert shown[-1] == "<span>Mar: $12.34</span>"
    draw_bars(canvas, labels, [10, 15.67, 20], [False] * 3)
    assert canvas._selected_bar == 1
    assert canvas.accessibleDescription() == "Mar: $15.67"
    assert canvas.toolTip() == "Mar: $15.67"
    draw_bars(canvas, ["Ene", "Feb", "Mar"], [10, 15.67, 20], [False] * 3)
    assert canvas._selected_bar is None
    assert canvas.toolTip() == ""
    canvas.close()


def test_leyenda_con_importes_y_porcentaje_de_segmento_pequeno(qapp):
    from PySide6.QtWidgets import QLabel

    from zyra.services.dashboard_service import CategoryShare
    from zyra.ui.widgets.charts import CategoryDonut

    widget = CategoryDonut()
    widget.resize(180, 250)
    widget.show()
    widget.set_categories([CategoryShare("ABARROTES", 999, 99.9),
                           CategoryShare("<b>OTRAS</b>", 1, 0.1)])
    qapp.processEvents()
    texts = [label.text() for label in widget.findChildren(QLabel)]
    assert "0.1%\n$1" in texts
    assert any("&lt;b&gt;OTRAS&lt;/b&gt;" in label.toolTip() for label in widget.findChildren(QLabel))
    assert "<b>OTRAS</b>: 0.1%, $1.00" in widget.accessibleDescription()
    widget.close()


def test_mensaje_vacio_en_canvas_estrecho_no_colapsa(qapp):
    import warnings

    from zyra.ui.widgets.charts import MplCanvas

    canvas = MplCanvas()
    canvas.resize(160, 309)
    canvas.show()
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        canvas.render_empty("Sin movimientos para este período")
        qapp.processEvents()
        canvas.draw()
    rect = canvas.fig.axes[0].texts[0].get_window_extent(canvas.get_renderer())
    assert rect.x0 >= 0 and rect.x1 <= canvas.fig.bbox.width
    canvas.close()
