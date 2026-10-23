"""Datos del dashboard.

Lo que más protegen estas pruebas: que las comparaciones sean justas. El
dashboard anterior comparaba el día a medias contra ayer completo y marcaba
"↓ 100%" en rojo todas las mañanas.
"""

from __future__ import annotations

import datetime as _dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Category, Product, Sale, SaleItem
from zyra.services import auth_service, dashboard_service
from zyra.services.dashboard_service import (
    PERIOD_MONTH,
    PERIOD_TODAY,
    PERIOD_WEEK,
    PERIOD_YEAR,
    window_for,
)

JUEVES_11AM = _dt.datetime(2026, 9, 17, 11, 0)


def _venta(fecha: _dt.datetime, total: float, costo: float, producto_id: int, metodo="efectivo"):
    """Inserta una venta con fecha fija. Directo a la base: el cobro real usa `now`."""
    with session_scope() as db:
        venta = Sale(date=fecha, total=total, payment=total, payment_method=metodo)
        db.add(venta)
        db.flush()
        db.add(
            SaleItem(
                sale_id=venta.id,
                product_id=producto_id,
                quantity=1,
                unit_price=total,
                unit_cost=costo,
                subtotal=total,
            )
        )


@pytest.fixture()
def tienda(catalog):
    """Catálogo con un producto por categoría, para probar agrupaciones."""
    with session_scope() as db:
        for nombre in ("BEBIDAS", "DULCES", "PAPELERÍA", "REGALOS", "JUGUETES", "SNACKS"):
            categoria = Category(name=nombre)
            db.add(categoria)
            db.flush()
            db.add(
                Product(
                    barcode=f"CAT-{nombre}",
                    name=f"PRODUCTO {nombre}",
                    search_name=f"PRODUCTO {nombre}",
                    sale_price=10,
                    cost_price=6,
                    stock=50,
                    category_id=categoria.id,
                )
            )
    return catalog


def _producto(nombre="REFRESCO") -> int:
    with session_scope() as db:
        return db.query(Product.id).filter(Product.name == nombre).scalar()


# ── Ventanas de tiempo ───────────────────────────────────────────────────


def test_hoy_se_compara_contra_ayer_a_la_misma_hora():
    """El bug que motivó el rediseño: nunca contra ayer completo."""
    ventana = window_for(PERIOD_TODAY, JUEVES_11AM)

    assert ventana.start == _dt.datetime(2026, 9, 17, 0, 0)
    assert ventana.previous_start == _dt.datetime(2026, 9, 16, 0, 0)
    assert ventana.previous_end == _dt.datetime(2026, 9, 16, 11, 0)


def test_la_semana_empieza_en_lunes():
    ventana = window_for(PERIOD_WEEK, JUEVES_11AM)

    assert ventana.start == _dt.datetime(2026, 9, 14, 0, 0)  # lunes
    assert ventana.start.weekday() == 0
    assert ventana.previous_start == _dt.datetime(2026, 9, 7, 0, 0)
    assert ventana.previous_end == _dt.datetime(2026, 9, 10, 11, 0)  # jueves pasado


def test_el_mes_compara_el_mismo_tramo():
    ventana = window_for(PERIOD_MONTH, JUEVES_11AM)

    assert ventana.start == _dt.datetime(2026, 9, 1)
    assert ventana.previous_start == _dt.datetime(2026, 8, 1)
    assert ventana.previous_end == _dt.datetime(2026, 8, 17, 11, 0)


def test_el_31_de_marzo_no_se_sale_de_febrero():
    """Febrero no tiene 31: el tramo anterior se recorta al fin de febrero."""
    ventana = window_for(PERIOD_MONTH, _dt.datetime(2026, 3, 31, 18, 0))

    assert ventana.previous_start == _dt.datetime(2026, 2, 1)
    # Fin exclusivo: ningún movimiento del primero de marzo entra en febrero.
    assert ventana.previous_end == _dt.datetime(2026, 3, 1)


def test_el_anio_compara_contra_el_mismo_tramo_del_anterior():
    ventana = window_for(PERIOD_YEAR, JUEVES_11AM)

    assert ventana.start == _dt.datetime(2026, 1, 1)
    assert ventana.previous_start == _dt.datetime(2025, 1, 1)
    assert ventana.previous_end.year == 2025


def test_un_periodo_desconocido_se_rechaza():
    with pytest.raises(ValueError, match="período válido"):
        window_for("cualquier-cosa", JUEVES_11AM)


# ── Métricas ─────────────────────────────────────────────────────────────


def test_sin_ventas_anteriores_no_hay_tendencia(catalog):
    """Si ayer no se vendió nada, "+100%" sería mentira. Mejor no decir nada."""
    _venta(JUEVES_11AM - _dt.timedelta(hours=1), 100, 60, _producto())

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.revenue.value == 100
    assert datos.revenue.change_pct is None


def test_la_tendencia_ignora_lo_vendido_ayer_despues_de_esta_hora(catalog):
    """A las 11 de hoy, lo que se vendió ayer a las 18:00 no cuenta todavía."""
    producto = _producto()
    ayer = JUEVES_11AM - _dt.timedelta(days=1)
    _venta(ayer.replace(hour=9), 100, 60, producto)   # cuenta
    _venta(ayer.replace(hour=18), 900, 500, producto)  # no cuenta aún
    _venta(JUEVES_11AM.replace(hour=10), 150, 90, producto)

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.revenue.previous == 100
    assert datos.revenue.change_pct == pytest.approx(50.0)


def test_las_ventas_fuera_del_periodo_no_cuentan(catalog):
    producto = _producto()
    _venta(JUEVES_11AM.replace(hour=10), 100, 60, producto)
    _venta(JUEVES_11AM - _dt.timedelta(days=40), 999, 500, producto)

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.revenue.value == 100
    assert datos.tickets.value == 1


def test_ticket_promedio_y_margen(catalog):
    producto = _producto()
    _venta(JUEVES_11AM.replace(hour=9), 100, 60, producto)
    _venta(JUEVES_11AM.replace(hour=10), 300, 180, producto)

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.avg_ticket.value == 200
    assert datos.profit.value == 160
    assert datos.margin_pct == pytest.approx(40.0)


def test_el_cajero_no_ve_la_utilidad(catalog):
    """Cuánto gana el negocio por pieza no es para todo el que atiende."""
    _venta(JUEVES_11AM.replace(hour=10), 100, 60, _producto())
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.revenue.value == 100
    assert datos.profit is None
    assert datos.margin_pct is None
    assert all(p.profit is None for p in datos.top_products)


# ── Series y agrupaciones ────────────────────────────────────────────────


def test_la_semana_tiene_siete_barras_y_marca_hoy(catalog):
    _venta(JUEVES_11AM.replace(hour=10), 100, 60, _producto())

    datos = dashboard_service.load(PERIOD_WEEK, JUEVES_11AM)

    assert [p.label for p in datos.series] == ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
    actuales = [p for p in datos.series if p.is_current]
    assert len(actuales) == 1 and actuales[0].label == "Jue"
    assert actuales[0].value == 100


def test_hoy_muestra_el_horario_aunque_no_haya_ventas(catalog):
    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    etiquetas = [p.label for p in datos.series]
    assert etiquetas[0] == "8h"
    assert etiquetas[-1] == "21h"


def test_el_anio_tiene_doce_meses(catalog):
    datos = dashboard_service.load(PERIOD_YEAR, JUEVES_11AM)

    assert len(datos.series) == 12
    assert [p for p in datos.series if p.is_current][0].label == "Sep"


def test_el_mes_tiene_una_barra_por_dia(catalog):
    datos = dashboard_service.load(PERIOD_MONTH, JUEVES_11AM)

    assert len(datos.series) == 30  # septiembre


def test_las_categorias_chicas_se_agrupan_en_otras(tienda):
    """La dona anterior encimaba rebanadas de 1–3%."""
    with session_scope() as db:
        productos = [
            pid for (pid,) in db.query(Product.id).filter(Product.barcode.like("CAT-%"))
        ]
    for i, pid in enumerate(productos):
        _venta(JUEVES_11AM.replace(hour=9, minute=i), 100 - i * 10, 50, pid)

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert len(datos.categories) == dashboard_service.MAX_CATEGORIES
    assert datos.categories[-1].name == "OTRAS"
    assert sum(c.share_pct for c in datos.categories) == pytest.approx(100.0)


def test_mezcla_de_formas_de_pago(catalog):
    producto = _producto()
    _venta(JUEVES_11AM.replace(hour=9), 300, 100, producto, "efectivo")
    _venta(JUEVES_11AM.replace(hour=10), 100, 50, producto, "tarjeta")

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    formas = {p.label: p.share_pct for p in datos.payments}
    assert formas == {"Efectivo": pytest.approx(75.0), "Tarjeta": pytest.approx(25.0)}


def test_la_hora_pico(catalog):
    producto = _producto()
    _venta(JUEVES_11AM.replace(hour=9), 50, 20, producto)
    _venta(JUEVES_11AM.replace(hour=10, minute=5), 200, 90, producto)
    _venta(JUEVES_11AM.replace(hour=10, minute=40), 150, 70, producto)

    datos = dashboard_service.load(PERIOD_TODAY, JUEVES_11AM)

    assert datos.busiest_hour == "10:00"


# ── Alertas ──────────────────────────────────────────────────────────────


def _claves(datos) -> set[str]:
    return {a.key for a in datos.alerts}


def test_avisa_si_la_caja_esta_cerrada(catalog, monkeypatch):
    from zyra.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "require_open_register", True)  # solo avisa si el negocio exige turno
    datos = dashboard_service.load(PERIOD_TODAY)

    assert "caja_cerrada" in _claves(datos)
    assert not datos.register_open


def test_no_avisa_con_la_caja_abierta(caja):
    datos = dashboard_service.load(PERIOD_TODAY)

    assert "caja_cerrada" not in _claves(datos)
    assert datos.register_open


def test_avisa_de_productos_agotados_y_stock_bajo(catalog):
    """GALLETAS tiene stock 2 con mínimo 5 en la fixture."""
    from zyra.services import stock_service

    refresco = catalog.find_by_code("1001")
    stock_service.adjust_stock(refresco.id, counted=0)

    claves = _claves(dashboard_service.load(PERIOD_TODAY))

    assert "agotados" in claves
    assert "stock_bajo" in claves


def test_avisa_de_creditos_vencidos(catalog):
    from zyra.services import loans_service

    loans_service.create_credit(
        "MOROSO", 400.0, 4, first_due_date=_dt.date.today() - _dt.timedelta(days=10)
    )

    alerta = next(a for a in dashboard_service.load().alerts if a.key == "creditos_vencidos")

    assert alerta.target == "Créditos"
    assert "400" in alerta.title


def test_avisa_si_nunca_se_ha_respaldado(catalog):
    alerta = next(a for a in dashboard_service.load().alerts if a.key == "respaldo")

    assert "Nunca" in alerta.detail


def test_no_avisa_de_respaldo_si_hay_uno_reciente(catalog):
    from zyra.services import backup_service

    backup_service.create_backup()

    assert "respaldo" not in _claves(dashboard_service.load())


def test_lo_urgente_va_primero(catalog):
    alertas = dashboard_service.load().alerts
    orden = {"urgente": 0, "atencion": 1, "info": 2}

    niveles = [orden[a.severity] for a in alertas]
    assert niveles == sorted(niveles)


def test_el_cajero_no_ve_alertas_de_cortes_ni_respaldos(catalog):
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    claves = _claves(dashboard_service.load())

    assert "respaldo" not in claves
    assert "cortes_descuadrados" not in claves


# ── Contrato ─────────────────────────────────────────────────────────────


def test_el_dashboard_completo_sobrevive_json(catalog):
    """Lo que devolvería `GET /dashboard` para una app de celular.

    Incluye un `Metric | None` anidado: el contrato serializable no
    desenvolvía opcionales, y `profit` volvía como diccionario.
    """
    _venta(JUEVES_11AM.replace(hour=10), 100, 60, _producto())
    datos = dashboard_service.load(PERIOD_WEEK, JUEVES_11AM)

    reconstruido = type(datos).from_json(datos.to_json())

    assert reconstruido == datos
    assert isinstance(reconstruido.profit, dashboard_service.Metric)
    assert isinstance(reconstruido.window, dashboard_service.PeriodWindow)
