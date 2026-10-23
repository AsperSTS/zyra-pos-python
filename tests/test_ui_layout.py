"""Que ninguna pantalla ni ventana se vea rota en un monitor chico.

Corre la app de verdad (sin pantalla) con un mes de operación inventada y
revisa cada sección y cada pestaña en cuatro tamaños, con un año completo de
operación y textos largos, más las ventanas emergentes principales en los
estados que cambian su contenido. Estas pruebas atraparon: la columna de pago
de 27 px en el Dashboard, la segunda fila de tarjetas recortada en Reportes,
el buscador de Créditos cortado y subtítulos que se salían de los diálogos.
"""

from __future__ import annotations

import time

import pytest

from zyra.ui.debug.overflow import find_overflow
from zyra.ui.debug.scenarios import dialog_scenarios

#: Alturas que se cumplen: 543 px (laptop 1366×768 con Windows al 125 % maximizada)
#: en adelante, y 940 px de ancho mínimo.
TAMANOS = [(940, 620), (1024, 576), (1093, 543), (1093, 614), (1280, 720), (1366, 768), (1920, 1080)]

#: Los diálogos también caben en 543 px: se bajaron los mínimos fijos.
TAMANOS_DIALOGOS = [(940, 620), (1024, 576), (1093, 543), (1093, 614), (1280, 720), (1366, 768), (1920, 1080)]


def _listas_permitidas(vista) -> set:
    """Las listas con desplazamiento propio que una pantalla puede tener."""
    permitidas = set()
    for atributo in ("breakdown_scroll", "categories_scroll", "payments_scroll"):
        if hasattr(vista, atributo):
            permitidas.add(getattr(vista, atributo))
    if hasattr(vista, "category_donut"):
        permitidas.add(vista.category_donut.legend_scroll)
    return permitidas


def _pump(qapp, times: int = 4) -> None:
    from zyra.ui.data_refresh import DataRefreshController

    deadline = time.monotonic() + 15
    for _ in range(times):
        qapp.processEvents()
    while any(controller.busy for widget in qapp.topLevelWidgets()
              for controller in widget.findChildren(DataRefreshController)):
        assert time.monotonic() < deadline, "La consulta no terminó"
        qapp.processEvents()
        time.sleep(.005)
    qapp.processEvents()


@pytest.fixture()
def tienda(db, qapp):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    from zyra.config.settings import get_settings

    seed_year(days=365, seed=11)
    from zyra.core.text import search_key
    from zyra.data.models import Category, Product, User

    with db.session() as session:
        product = session.query(Product).first()
        product.name = "COMAL DE BARRO ARTESANAL GRANDE SIN CÓDIGO DE BARRAS"
        product.search_name = search_key(product.name)
        session.query(Category).first().name = "FERRETERÍA Y UTENSILIOS PARA EL HOGAR"
        session.query(User).filter(User.name == "ROSA").one().name = "ROSA MARÍA GUADALUPE HERNÁNDEZ MARTÍNEZ"
    get_settings().business_name = "ABARROTES Y REGALOS LA ESQUINA DE DOÑA ROSA"
    auth_service.login("ROSA MARÍA GUADALUPE HERNÁNDEZ MARTÍNEZ", "5829")
    return qapp


@pytest.mark.parametrize("width,height", TAMANOS)
def test_ninguna_pantalla_se_desborda(tienda, width, height):
    from PySide6.QtWidgets import QScrollArea, QStyle, QStyleOptionButton

    from zyra.core.formatting import fmt_money
    from zyra.services.reports_service import PRESET_30_DAYS, PRESET_THIS_YEAR
    from zyra.ui.main_window import MainWindow
    from zyra.ui.sidebar import NAV_ITEMS

    ventana = MainWindow()
    ventana.showNormal()
    ventana.show()
    _pump(tienda)
    ventana.resize(width, height)
    _pump(tienda)

    problemas = []
    for indice, item in enumerate(NAV_ITEMS):
        ventana.navigate(indice)
        _pump(tienda)
        vista = ventana.views[indice]
        # La guía «Cómo leer las cifras» es una página de lectura con su propio scroll: es lo esperado, no un desborde.
        scrolls = {s for s in vista.findChildren(QScrollArea) if s.accessibleName() != "Cómo leer las cifras del negocio"}
        # Sólo se permite el desplazamiento propio de las listas: la leyenda de la dona
        # de categorías y, en el Dashboard, la lista de alertas. Ningún scroll de página.
        permitidos = _listas_permitidas(vista)
        if item.label == "Dashboard":
            assert scrolls == permitidos | {vista.alert_list}
            assert vista.alerts_card.isAncestorOf(vista.alert_list)
        else:
            assert scrolls <= permitidos, f"{item.label}: scroll de página"
        pestanas = getattr(vista, "tabs", None)
        periods = ("hoy", "semana", "mes", "anio") if item.label == "Dashboard" else (None,)
        if item.label == "Reportes":
            periods = (PRESET_30_DAYS, PRESET_THIS_YEAR)
        for period in periods:
            if item.label == "Dashboard":
                vista.segmented._buttons[period].click()
            elif item.label == "Reportes":
                vista._apply_preset(period)
                best = vista._report.best_row
                if best is not None:
                    assert vista.lbl_best.text().endswith(fmt_money(best.net_revenue))
            _pump(tienda)
            if item.label == "Dashboard":
                for key, button in vista.segmented._buttons.items():
                    option = QStyleOptionButton()
                    option.initFrom(button)
                    contents = button.style().subElementRect(QStyle.SE_PushButtonContents, option, button)
                    assert contents.width() >= button.fontMetrics().horizontalAdvance(button.text()), key
                    assert button.width() - contents.width() >= 28, key
                    assert contents.height() >= button.fontMetrics().height() + 4, key
                assert vista.segmented.current() == period
                assert vista.segmented._buttons[period].isChecked()
            for t in range(pestanas.count() if pestanas is not None else 1):
                if pestanas is not None:
                    pestanas.setCurrentIndex(t)
                    _pump(tienda)
                donde = item.label + (f" / {pestanas.tabText(t)}" if pestanas is not None else "")
                problemas += [f"{donde}: {p}" for p in find_overflow(ventana)]
                if item.label == "Dashboard" and t == 1:
                    for index in range(vista.breakdown_tabs.count()):
                        vista.breakdown_tabs.setCurrentIndex(index)
                        _pump(tienda)
                        problemas += [f"{donde}: {p}" for p in find_overflow(ventana)]
    assert (ventana.width(), ventana.height()) == (width, height)
    ventana.close()

    assert not problemas, "\n".join(problemas)


@pytest.mark.parametrize("width,height", TAMANOS_DIALOGOS)
def test_las_ventanas_no_se_desbordan(tienda, width, height):
    casos = dialog_scenarios()

    problemas = []
    for nombre, dialogo, pasos in casos:
        dialogo.show()
        _pump(tienda)
        problemas += [f"{nombre}: {p}" for p in find_overflow(dialogo)]
        assert dialogo.width() <= width and dialogo.height() <= height, f"{nombre}: {dialogo.size()} excede {width}×{height}"
        for paso in pasos:
            paso()
            _pump(tienda)
            problemas += [f"{nombre} (tras cambiar): {p}" for p in find_overflow(dialogo)]
            assert dialogo.width() <= width and dialogo.height() <= height, nombre
        tabs = getattr(dialogo, "tabs", None)
        if tabs is not None:
            for index in range(tabs.count()):
                tabs.setCurrentIndex(index)
                _pump(tienda)
                problemas += [f"{nombre} / {tabs.tabText(index)}: {p}" for p in find_overflow(dialogo)]
        assert dialogo.width() <= width and dialogo.height() <= height
        dialogo.close()

    assert not problemas, "\n".join(problemas)


def test_actualizar_una_celda_no_deja_insignias_duplicadas(qapp):
    from PySide6.QtWidgets import QLabel

    from zyra.ui.widgets import Badge, StyledTable

    table = StyledTable(["PAGO"])
    table.setRowCount(1)
    table.resize(400, 200)
    table.show()
    table.setCellWidget(0, 0, Badge("EFECTIVO"))
    _pump(qapp)
    table.setCellWidget(0, 0, Badge("TRANSFERENCIA"))
    _pump(qapp)
    assert [label.text() for label in table.findChildren(QLabel) if label.isVisible()] == ["TRANSFERENCIA"]
    table.close()


def test_alertas_en_lista_vertical_por_prioridad_y_con_acceso(tienda):
    from PySide6.QtWidgets import QScrollArea

    from zyra.ui.views.dashboard import DashboardView

    vista = DashboardView()
    vista.resize(868, 620)
    vista.show()
    vista.refresh()
    _pump(tienda)
    alerts = vista._data.alerts
    assert len(alerts) > 1
    assert vista.alert_list in vista.findChildren(QScrollArea)
    assert len(vista.alert_list.items) >= len(alerts)
    opened = []
    vista.navigate_requested.connect(opened.append)
    listing = vista.alert_list
    items = [listing._layout.itemAt(i).widget() for i in range(len(listing.items))]
    levels = [item.header.level.text() for item in items]
    ranks = {"Urgente": 0, "Revisar": 1, "En orden": 2}
    assert levels == sorted(levels, key=ranks.get)
    for item in items:
        before = len(opened)
        item.header.click()
        _pump(tienda)
        assert item.details.isVisible()
        assert len(opened) == before
        if item.alert.target and item.alert.action_label:
            item.action_button.click()
            assert opened[-1] == item.alert.target
    assert listing.verticalScrollBar().maximum() > 0
    assert listing.horizontalScrollBar().maximum() == 0
    assert not find_overflow(vista)
    vista.close()


def test_insights_muestra_todos_los_hallazgos_sin_scroll_de_pantalla(tienda):
    from PySide6.QtWidgets import QScrollArea

    from zyra.services import insights_service
    from zyra.ui.main_window import MainWindow
    from zyra.ui.views.insights import INSIGHTS_PER_PAGE, InsightCard

    ventana = MainWindow()
    ventana.resize(1280, 720)
    ventana.show()
    ventana.navigate_to("Análisis")
    _pump(tienda)
    vista = ventana.views[ventana.sidebar.index_of("Análisis")]

    guia = "Cómo leer las cifras del negocio"  # la guía de lectura tiene su propio scroll a propósito
    assert {s for s in vista.findChildren(QScrollArea) if s.accessibleName() != guia} <= {vista.category_donut.legend_scroll}
    vista.tabs.setCurrentIndex(1)
    _pump(tienda)
    total = len(insights_service.all_insights(30))
    paginas = max(1, (total + INSIGHTS_PER_PAGE - 1) // INSIGHTS_PER_PAGE)
    vistos = 0
    problemas = []
    for indice in range(paginas):
        visibles = [card for card in vista.findChildren(InsightCard) if card.isVisible()]
        vistos += len(visibles)
        assert len(visibles) <= INSIGHTS_PER_PAGE
        assert vista.lbl_page.text() == f"Página {indice + 1} de {paginas}"
        problemas += find_overflow(ventana)
        if indice < paginas - 1:
            assert vista.btn_next.isEnabled()
            vista.btn_next.click()
            _pump(tienda)

    assert vistos == total
    assert not vista.btn_next.isEnabled()

    ventana.resize(940, 620)
    vista._show_page(0)
    _pump(tienda)
    problemas += find_overflow(ventana)
    for _ in range(1, paginas):
        vista.btn_next.click()
        _pump(tienda)
        problemas += find_overflow(ventana)
    vista.tabs.setCurrentIndex(0)
    _pump(tienda)
    problemas += find_overflow(ventana)

    assert not problemas, "\n".join(problemas)
    ventana.close()


@pytest.mark.parametrize("height", [614, 543])
def test_la_ventana_no_crece_fuera_de_la_pantalla(tienda, height):
    """Antes, cada pantalla pedía su propia altura y la ventana crecía sola hasta
    648 px: una laptop de 1366×768 la veía cortada por abajo. Ahora la ventana se
    queda del tamaño pedido y la barra lateral se compacta para caber."""
    from zyra.ui.main_window import MainWindow
    from zyra.ui.sidebar import NAV_ITEMS

    ventana = MainWindow()
    ventana.showNormal()
    ventana.show()
    _pump(tienda)
    ventana.resize(1093, height)
    _pump(tienda)
    assert ventana.sidebar._compact
    for indice in range(len(NAV_ITEMS)):
        ventana.navigate(indice)
        _pump(tienda)
        assert ventana.height() == height, NAV_ITEMS[indice].label
    ventana.close()


def test_al_abrir_con_un_tamano_bajo_guardado_no_crece(tienda, qapp, monkeypatch):
    """Regresión: el tamaño guardado se aplicaba antes de compactar la barra, y Qt
    abría la ventana a la altura normal de la barra (más alta que la pantalla).

    La pantalla de pruebas mide 800 px, menos que el mínimo de la ventana, así que
    aquí se simula una pantalla de 1366×768 para que se use el tamaño guardado."""
    from PySide6.QtCore import QRect

    from zyra.config.settings import get_settings
    from zyra.ui.main_window import MainWindow

    class _Pantalla:
        def availableGeometry(self):  # noqa: N802 - API de Qt
            return QRect(0, 0, 1366, 768)

    monkeypatch.setattr(MainWindow, "screen", lambda self: _Pantalla())
    settings = get_settings()
    settings.window_maximized = False
    settings.window_width, settings.window_height = 1093, 543
    ventana = MainWindow()
    ventana.show()
    _pump(tienda)
    assert ventana.sidebar._compact
    assert ventana.height() == 543
    ventana.close()
