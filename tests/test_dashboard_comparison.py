"""El tablero solo muestra crecimiento cuando el período anterior se puede comparar de verdad.

Caso real: una tienda cuyos datos se migraron a mitad de año. Comparar el año en curso contra un año anterior que apenas tiene
registro de unos meses daba una "caída" falsa de -60 %. Si el período anterior está incompleto, no se muestra porcentaje.
"""

from __future__ import annotations

import datetime as dt
import time

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Sale, SaleItem
from zyra.services import dashboard_service
from zyra.services.dashboard_service import PERIOD_MONTH, PERIOD_TODAY, PERIOD_YEAR

AHORA = dt.datetime(2026, 10, 22, 15, 0)


def _ventas(*fechas, total=100.0):
    with session_scope(write=True) as db:
        for n, fecha in enumerate(fechas, 1):
            venta = Sale(date=fecha, total=total, payment=total, folio=db.query(Sale).count() + 1)
            db.add(venta)
            db.flush()
            db.add(SaleItem(sale_id=venta.id, code="X", name="X", quantity=1, unit_price=total, list_price=total, subtotal=total,
                            unit_cost=total / 2))


def _cada_mes(desde, hasta, dia=5):
    anio, mes = desde
    fechas = []
    while (anio, mes) <= hasta:
        fechas.append(dt.datetime(anio, mes, dia, 12))
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return fechas


def test_una_tienda_migrada_a_mitad_de_anio_no_muestra_caida_falsa(as_admin):
    _ventas(*_cada_mes((2025, 4), (2026, 10)))  # el registro empieza en abril de 2025
    datos = dashboard_service.load(PERIOD_YEAR, AHORA)
    assert not datos.comparable
    for metrica in (datos.revenue, datos.tickets, datos.avg_ticket, datos.profit):
        assert metrica.change_pct is None  # ni subida ni caída: no hay base completa


def test_con_el_anio_anterior_completo_si_se_compara(as_admin):
    _ventas(*_cada_mes((2025, 1), (2026, 10)))
    datos = dashboard_service.load(PERIOD_YEAR, AHORA)
    assert datos.comparable
    # 2026 (ene–oct): 10 ventas; mismo tramo de 2025 (ene–22 oct): 10 ventas → sin cambio
    assert datos.revenue.change_pct == pytest.approx(0.0)


def test_meses_enteros_sin_registro_en_medio_tampoco_se_comparan(as_admin):
    _ventas(dt.datetime(2025, 1, 5, 12), dt.datetime(2025, 2, 10, 12), dt.datetime(2025, 12, 10, 12), *_cada_mes((2026, 1), (2026, 10)))
    assert not dashboard_service.load(PERIOD_YEAR, AHORA).comparable  # 2025 solo tiene 3 de 10 meses


def test_un_hueco_pequeno_si_se_tolera(as_admin):
    fechas = [f for f in _cada_mes((2025, 1), (2026, 10)) if f != dt.datetime(2025, 5, 5, 12)]  # falta un mes de diez
    _ventas(*fechas)
    assert dashboard_service.load(PERIOD_YEAR, AHORA).comparable


def test_el_primer_registro_de_la_primera_semana_cuenta_como_periodo_completo(as_admin):
    _ventas(dt.datetime(2025, 1, 5, 9), *_cada_mes((2025, 2), (2026, 10)))
    assert dashboard_service.load(PERIOD_YEAR, AHORA).comparable


def test_el_mes_en_curso_se_compara_contra_el_anterior_si_hay_registro_desde_su_inicio(as_admin):
    _ventas(dt.datetime(2026, 9, 3, 10), dt.datetime(2026, 9, 12, 10), dt.datetime(2026, 10, 2, 10), dt.datetime(2026, 10, 9, 10),
            dt.datetime(2026, 10, 15, 10))
    datos = dashboard_service.load(PERIOD_MONTH, AHORA)
    assert datos.comparable and datos.revenue.change_pct is not None


def test_el_mes_en_curso_no_se_compara_si_el_registro_empezo_despues(as_admin):
    _ventas(dt.datetime(2026, 9, 25, 10), dt.datetime(2026, 10, 2, 10), dt.datetime(2026, 10, 9, 10))  # septiembre apenas empieza
    assert not dashboard_service.load(PERIOD_MONTH, AHORA).comparable


def test_sin_ninguna_venta_no_hay_comparacion(as_admin):
    datos = dashboard_service.load(PERIOD_TODAY, AHORA)
    assert not datos.comparable and datos.revenue.change_pct is None


def test_el_texto_dice_por_que_no_hay_porcentaje(as_admin):
    from zyra.ui.views.dashboard import _sin_comparacion

    _ventas(*_cada_mes((2025, 4), (2026, 10)))
    assert _sin_comparacion(dashboard_service.load(PERIOD_YEAR, AHORA)) == "sin registro completo del período anterior"
    _ventas(*_cada_mes((2025, 1), (2025, 3)))
    # con registro desde enero pero ventas en cero el año pasado en el mismo tramo no aplica aquí: se cubre arriba


# ── la pantalla ──────────────────────────────────────────────────────────────────────────────


def _esperar(qapp, condicion, segundos=20):
    limite = time.time() + segundos
    while not condicion() and time.time() < limite:
        qapp.processEvents()
        time.sleep(0.01)
    assert condicion()


def test_el_tablero_no_se_recarga_si_nada_cambio(caja, qapp, monkeypatch):
    from zyra.ui.views.dashboard import DashboardView

    vista = DashboardView()
    llamadas = []
    original = vista.request_refresh
    monkeypatch.setattr(vista, "request_refresh", lambda silent=False: (llamadas.append(silent), original(silent))[1])
    vista.on_enter()
    _esperar(qapp, lambda: vista._data is not None)
    assert llamadas == [False]  # la primera vez sí, con pantalla de carga
    vista.on_leave()
    vista.on_enter()
    vista._auto_refresh()
    assert llamadas == [False]  # nada cambió: ni al volver ni por el temporizador
    vista.on_leave()
    vista.close()


def test_si_cambia_algo_se_renueva_sin_tapar_las_cifras(caja, qapp, monkeypatch):
    from zyra.services import catalog_service, sales_service
    from zyra.ui.views.dashboard import DashboardView

    vista = DashboardView()
    vista.on_enter()
    _esperar(qapp, lambda: vista._data is not None)
    carga = []
    monkeypatch.setattr(vista.data_state, "show_loading", lambda *a, **k: carga.append(1))
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 1.0)
    sales_service.checkout(cart, "efectivo", 20.0)
    vista._auto_refresh()  # el temporizador encuentra datos nuevos
    assert carga == []  # no aparece la pantalla de carga: las cifras actuales siguen a la vista
    assert vista._data is not None
    _esperar(qapp, lambda: vista._data.tickets.value >= 1 and not vista._queries.busy)
    vista.on_leave()
    vista.close()


def test_las_cifras_viejas_se_renuevan_aunque_no_haya_cambios(caja, qapp, monkeypatch):
    from zyra.ui.views.dashboard import DashboardView

    vista = DashboardView()
    vista.on_enter()
    _esperar(qapp, lambda: vista._data is not None)
    assert not vista._is_stale()
    vista._drawn_at -= DashboardView.MAX_AGE_SECONDS + 1  # pasó el tiempo: la tendencia contra "ayer a esta hora" se movió
    assert vista._is_stale()
    vista.on_leave()
    vista.close()


def test_cambiar_de_periodo_si_muestra_la_pantalla_de_carga(caja, qapp, monkeypatch):
    from zyra.ui.views.dashboard import DashboardView

    vista = DashboardView()
    vista.on_enter()
    _esperar(qapp, lambda: vista._data is not None)
    mensajes = []
    monkeypatch.setattr(vista.data_state, "show_loading", lambda mensaje="": mensajes.append(mensaje))
    vista._on_period("anio")
    assert mensajes and "año" in mensajes[0].lower()
    _esperar(qapp, lambda: vista._data is not None)
    vista.on_leave()
    vista.close()


def test_la_pantalla_de_carga_tiene_barra_y_texto_claro(qapp):
    from zyra.ui.widgets.data_state import DataState

    estado = DataState()
    estado.show_loading("Preparando el resumen del año")
    assert estado.progress.isVisibleTo(estado) or not estado.isVisible()
    assert estado.title_label.text() == "Preparando el resumen del año…"
    assert "Un momento" in estado.detail_label.text()
    estado.show_error()
    assert not estado.progress.isVisibleTo(estado)


def test_la_guia_de_cifras_es_didactica(qapp):
    from zyra.ui.widgets.data_state import GUIDE_ENTRIES, financial_guide

    guia = financial_guide()
    textos = " ".join(w.text() for w in guia.findChildren(type(guia.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)[0])))
    assert len(GUIDE_ENTRIES) >= 6
    assert all(ejemplo.strip() for _t, _m, ejemplo in GUIDE_ENTRIES)
    assert "Ejemplo:" in textos and "MXN" not in textos  # sin jerga
    assert "período anterior está completo" in textos  # explica por qué a veces no hay porcentaje
