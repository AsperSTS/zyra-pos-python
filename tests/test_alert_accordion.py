"""Regresiones de interacción, refresco y ajuste de la lista de avisos."""

from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QVBoxLayout, QWidget

from zyra.services.dashboard_service import Alert
from zyra.ui.debug.overflow import find_overflow
from zyra.ui.style import apply_palette
from zyra.ui.widgets.alerts import AlertList


def _pump(app):
    for _ in range(8):
        app.processEvents()


@pytest.fixture()
def listing(qapp):
    apply_palette(qapp)
    root = QWidget()
    layout = QVBoxLayout(root)
    alerts = AlertList()
    layout.addWidget(alerts)
    root.resize(280, 260)
    root.show()
    yield root, alerts, qapp
    root.close()
    root.deleteLater()
    _pump(qapp)


def _alert(key="stock", severity="urgente", **changes):
    alert = Alert(key, severity, "Productos agotados", "Hay 12 productos sin existencias.",
                  "Inventario", "Ver inventario")
    return replace(alert, **changes)


def test_clic_en_titulo_despliega_sin_navegar_y_accion_abre_destino(listing):
    root, alerts, app = listing
    alerts.set_alerts([_alert()])
    _pump(app)
    item = alerts.items["stock"]
    opened = []
    alerts.action.connect(opened.append)
    # El texto también pertenece al área pulsable, no sólo la flecha.
    position = item.header.title.mapTo(item.header, QPoint(5, 5))
    QTest.mouseClick(item.header, Qt.LeftButton, pos=position)
    _pump(app)
    assert item.details.isVisible()
    assert not opened
    QTest.mouseClick(item.action_button, Qt.LeftButton)
    assert opened == ["Inventario"]
    QTest.mouseClick(item.header, Qt.LeftButton, pos=position)
    _pump(app)
    assert not item.details.isVisible()
    assert not find_overflow(root)


@pytest.mark.parametrize("key", [Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter])
def test_detalle_operable_con_teclado(listing, key):
    _, alerts, app = listing
    alerts.set_alerts([_alert()])
    _pump(app)
    item = alerts.items["stock"]
    item.header.setFocus()
    QTest.keyClick(item.header, key)
    _pump(app)
    assert item.header.hasFocus()
    assert item.details.isVisible()
    assert "abierto" in item.header.accessibleDescription()
    QTest.keyClick(item.header, key)
    _pump(app)
    assert not item.details.isVisible()
    assert "cerrado" in item.header.accessibleDescription()


def test_tab_llega_a_la_accion_y_espacio_activa_destino(listing):
    _, alerts, app = listing
    alerts.set_alerts([_alert()])
    _pump(app)
    item = alerts.items["stock"]
    opened = []
    alerts.action.connect(opened.append)
    item.header.setFocus()
    QTest.keyClick(item.header, Qt.Key_Space)
    QTest.keyClick(item.header, Qt.Key_Tab)
    assert item.action_button.hasFocus()
    QTest.keyClick(item.action_button, Qt.Key_Space)
    assert opened == ["Inventario"]


def test_actualizacion_conserva_expansion_foco_y_scroll_y_actualiza_detalle(listing):
    _, alerts, app = listing
    data = [_alert(str(i)) for i in range(12)]
    alerts.set_alerts(data)
    _pump(app)
    first = alerts.items["0"]
    last = alerts.items["11"]
    first.header.click()
    last.header.click()
    last.header.setFocus()
    _pump(app)
    bar = alerts.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    before = bar.value()
    data[0] = replace(data[0], detail="Ahora son 19 productos sin existencias.")
    alerts.set_alerts(data)
    _pump(app)
    assert alerts.items["0"] is first
    assert alerts.items["11"] is last
    assert first.details.isVisible() and last.details.isVisible()
    assert last.header.hasFocus()
    assert bar.value() == before
    assert "19" in first.explanation.text()


def test_orden_por_prioridad_y_aviso_resuelto_desaparece(listing):
    _, alerts, app = listing
    data = [_alert("ok", "bueno"), _alert("revisar", "atencion"), _alert("urgente")]
    alerts.set_alerts(data)
    _pump(app)
    headers = [alerts._layout.itemAt(i).widget().header for i in range(3)]
    assert [h.level.text() for h in headers] == ["Urgente", "Revisar", "En orden"]
    removed = alerts.items["urgente"]
    removed.header.click()
    alerts.set_alerts(data[:2])
    assert "urgente" not in alerts.items
    assert not removed.isVisible()
    _pump(app)
    assert len(alerts.items) == 2


@pytest.mark.parametrize("width,height", [(215, 240), (280, 320), (360, 400), (500, 600)])
def test_textos_largos_se_ajustan_sin_scroll_horizontal(listing, width, height):
    root, alerts, app = listing
    root.resize(width, height)
    title = "Productos de ferretería y utensilios para el hogar sin existencias " * 3
    detail = "Revise las existencias de cada producto antes de registrar una entrada. " * 8
    alerts.set_alerts([_alert(str(i), title=title, detail=detail) for i in range(6)])
    _pump(app)
    for item in alerts.items.values():
        item.header.click()
    _pump(app)
    assert alerts.verticalScrollBar().maximum() > 0
    assert alerts.horizontalScrollBar().maximum() == 0
    assert alerts.widget().width() <= alerts.viewport().width()
    assert not find_overflow(root)


def test_textos_externos_se_muestran_literales_y_aviso_sin_accion(listing):
    _, alerts, app = listing
    alerts.set_alerts([_alert(title="<b>PRODUCTO</b>", detail="<img src=x> & revisar",
                            target="", action_label="")])
    _pump(app)
    item = alerts.items["stock"]
    item.header.click()
    _pump(app)
    assert item.header.title.textFormat() == Qt.PlainText
    assert item.explanation.textFormat() == Qt.PlainText
    assert not item.action_button.isVisible()


def test_claves_duplicadas_no_destruyen_la_lista_existente(listing):
    _, alerts, app = listing
    alerts.set_alerts([_alert()])
    _pump(app)
    old = alerts.items["stock"]
    with pytest.raises(ValueError, match="únicas"):
        alerts.set_alerts([_alert(), _alert()])
    assert alerts.items == {"stock": old}


def test_tab_sigue_el_orden_visible_si_cambia_la_prioridad(listing):
    _, alerts, app = listing
    first = _alert("primero", "urgente")
    second = _alert("segundo", "atencion")
    alerts.set_alerts([first, second])
    _pump(app)
    alerts.set_alerts([replace(first, severity="bueno"), replace(second, severity="urgente")])
    _pump(app)
    urgent = alerts.items["segundo"]
    good = alerts.items["primero"]
    urgent.header.setFocus()
    QTest.keyClick(urgent.header, Qt.Key_Tab)
    assert good.header.hasFocus()


def test_palabra_larga_no_ensancha_la_lista(listing):
    root, alerts, app = listing
    alerts.set_alerts([_alert(title="PRODUCTO" * 40, detail="REFERENCIA" * 80)])
    _pump(app)
    alerts.items["stock"].header.click()
    _pump(app)
    assert alerts.widget().width() <= alerts.viewport().width()
    assert not find_overflow(root)
