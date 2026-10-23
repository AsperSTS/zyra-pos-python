"""Fechas por cifra y fallos visibles sin presentar una instantánea anterior."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from zyra.services import (
    auth_service,
    dashboard_service,
    expenses_service,
    insights_service,
    sales_service,
)
from zyra.ui.views.dashboard import DashboardView
from zyra.ui.views.insights import InsightsView
from zyra.ui.widgets import KPICard
from zyra.ui.widgets.data_state import metric_period


@pytest.fixture(params=[DashboardView, InsightsView], ids=["dashboard", "analysis"])
def screen(request, caja, qapp):
    cart = sales_service.Cart()
    cart.add(caja.find_by_code("1001"), 1)
    sales_service.checkout(cart, "efectivo", 20)
    view = request.param()
    view.resize(1280, 720)
    view.show()
    view.refresh()
    qapp.processEvents()
    yield view
    view.close()


def backend(view):
    return (dashboard_service, "load", view.segmented) if isinstance(view, DashboardView) else (insights_service, "overview", view.cmb_period)


def test_fallo_oculta_cifras_anteriores_y_reintento_recupera(screen, monkeypatch, qapp):
    module, method, selector = backend(screen)
    original = getattr(module, method)
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        assert screen.data_state.state == "loading"
        assert not screen.data_state.content.isVisible()
        assert not selector.isEnabled()
        screen.refresh()  # Una segunda llamada no reentra al servicio.
        raise RuntimeError("SQL interno con datos que no deben aparecer")

    monkeypatch.setattr(module, method, fail)
    screen.refresh()
    qapp.processEvents()
    assert len(calls) == 1
    assert screen.data_state.state == "error"
    assert screen.data_state.message_page.isVisible()
    assert not screen.data_state.content.isVisible()
    assert "SQL" not in screen.data_state.detail_label.text()
    assert selector.isEnabled()
    assert screen.data_state.retry_button.isVisible()
    if isinstance(screen, DashboardView):
        assert screen._data is None
    else:
        assert screen._overview is None
    monkeypatch.setattr(module, method, original)
    screen.data_state.retry_button.setFocus()
    QTest.keyClick(screen.data_state.retry_button, Qt.Key_Space)
    qapp.processEvents()
    assert screen.data_state.state == "ready"
    assert screen.data_state.content.isVisible()


def test_fallo_de_renderizado_tambien_oculta_datos(screen, monkeypatch):
    target = "_render_kpis" if isinstance(screen, DashboardView) else "_render_metrics"

    def fail(*args):
        raise ValueError("fallo al dibujar")

    monkeypatch.setattr(screen, target, fail)
    screen.refresh()
    assert screen.data_state.state == "error"
    assert not screen.data_state.content.isVisible()


def test_perdida_de_permiso_oculta_datos_y_reintento(screen, qapp):
    auth_service.logout()
    screen.refresh()
    qapp.processEvents()
    assert screen.data_state.state == "error"
    assert screen.data_state.title_label.text() == "Acceso no disponible"
    assert not screen.data_state.content.isVisible()
    assert not screen.data_state.retry_button.isVisible()


def test_cada_tarjeta_declara_periodo_corte_definicion_y_unidad(screen):
    data = screen._data if isinstance(screen, DashboardView) else screen._overview
    cards = screen.data_state.content.findChildren(KPICard)
    assert len(cards) == 4
    for card in cards:
        assert card.period_label._full == metric_period(data.window)
        assert f"{data.window.end:%d/%m/%Y %H:%M}" in card.accessibleDescription()
        assert "fin excluido" in card.accessibleDescription()
        assert card.value_label.text() in card.accessibleName()
        assert f"Período {data.window.label}" in card.accessibleDescription()
        if "Tickets" not in card.title_label._full:
            assert "MXN" in card.accessibleDescription()


@pytest.mark.parametrize("view_class", [DashboardView, InsightsView])
def test_vacio_es_distinto_de_error_y_alertas_siguen_accesibles(as_admin, qapp, view_class):
    view = view_class()
    view.show()
    view.refresh()
    qapp.processEvents()
    assert view.data_state.state == "empty"
    assert view.data_state.empty_label.isVisible()
    assert view.data_state.content.isVisible()
    assert not view.data_state.message_page.isVisible()
    view.close()


def test_gastos_sin_ventas_no_se_presentan_como_periodo_vacio(as_admin, qapp):
    expenses_service.add_expense("LUZ", 10)
    view = InsightsView()
    view.refresh()
    assert view.data_state.state == "ready"
    assert view._overview.metrics.expenses == 10
    view.close()


def test_tarjeta_actualiza_nombre_accesible(qapp):
    card = KPICard("Ventas netas", "$0.00")
    card.set_value("$20.00")
    assert card.accessibleName() == "Ventas netas: $20.00"


def test_cambio_de_periodo_fallido_no_muestra_periodo_anterior(screen, monkeypatch, qapp):
    module, method, _selector = backend(screen)
    original = getattr(module, method)

    def fail(*args, **kwargs):
        raise RuntimeError("fallo")

    monkeypatch.setattr(module, method, fail)
    if isinstance(screen, DashboardView):
        screen.segmented._buttons["mes"].click()
    else:
        screen.cmb_period.setCurrentIndex(2)
    from test_ui_layout import _pump

    _pump(qapp)
    assert screen.data_state.state == "error"
    monkeypatch.setattr(module, method, original)
    screen.data_state.retry_button.click()
    qapp.processEvents()
    data = screen._data if isinstance(screen, DashboardView) else screen._overview
    assert data.window.key == "mes" if isinstance(screen, DashboardView) else data.days == 90
    assert screen.data_state.state == "ready"


def test_definiciones_consultables_por_teclado(screen, qapp):
    from PySide6.QtWidgets import QLabel

    screen.tabs.setCurrentIndex(screen.tabs.count() - 1)
    qapp.processEvents()
    guide = screen.tabs.currentWidget()
    assert guide.accessibleName() == "Cómo leer las cifras del negocio"
    textos = [label.text() for label in guide.findChildren(QLabel)]
    assert "Utilidad estimada" in textos  # cada concepto tiene su propio título, todos a la vista (sin elegir de una lista)
    assert any("costo" in t and t.startswith("Ejemplo:") for t in textos)
    screen.refresh()
    assert screen.tabs.currentWidget() is guide
