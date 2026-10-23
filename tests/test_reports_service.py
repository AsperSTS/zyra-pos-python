"""Reportes por rango.

Lo que protegen: que no haya huecos en la gráfica, que las semanas y los meses
se armen bien, que la comparación sea contra un período de la misma duración
y que un cajero no pueda sacar utilidades por esta puerta.
"""

from __future__ import annotations

import csv
import datetime as _dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Expense, Product, Sale, SaleItem
from zyra.services import auth_service, reports_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.reports_service import (
    GROUP_DAY,
    GROUP_MONTH,
    GROUP_WEEK,
    PRESET_7_DAYS,
    PRESET_LAST_MONTH,
    PRESET_THIS_MONTH,
    PRESET_THIS_YEAR,
    PRESET_TODAY,
    SalesReport,
    range_for,
    suggested_group,
)

JUEVES = _dt.date(2026, 9, 17)


def _venta(fecha: _dt.datetime, total: float, costo: float, metodo: str = "efectivo") -> None:
    with session_scope() as db:
        producto = db.query(Product.id).filter(Product.name == "REFRESCO").scalar()
        venta = Sale(date=fecha, total=total, payment=total, payment_method=metodo)
        db.add(venta)
        db.flush()
        db.add(
            SaleItem(
                sale_id=venta.id,
                product_id=producto,
                quantity=2,
                unit_price=total / 2,
                unit_cost=costo / 2,
                subtotal=total,
            )
        )


def _a_las(dia: _dt.date, hora: int = 12) -> _dt.datetime:
    return _dt.datetime.combine(dia, _dt.time(hora))


# ── Rangos ───────────────────────────────────────────────────────────────


def test_atajos_de_rango():
    assert range_for(PRESET_TODAY, JUEVES) == (JUEVES, JUEVES)
    assert range_for(PRESET_7_DAYS, JUEVES) == (_dt.date(2026, 9, 11), JUEVES)
    assert range_for(PRESET_THIS_MONTH, JUEVES) == (_dt.date(2026, 9, 1), JUEVES)
    assert range_for(PRESET_LAST_MONTH, JUEVES) == (_dt.date(2026, 8, 1), _dt.date(2026, 8, 31))
    assert range_for(PRESET_THIS_YEAR, JUEVES) == (_dt.date(2026, 1, 1), JUEVES)


def test_mes_pasado_en_enero_es_diciembre_del_anio_anterior():
    assert range_for(PRESET_LAST_MONTH, _dt.date(2027, 1, 10)) == (_dt.date(2026, 12, 1), _dt.date(2026, 12, 31))


def test_agrupacion_sugerida_segun_el_largo_del_rango():
    assert suggested_group(JUEVES - _dt.timedelta(days=29), JUEVES) == GROUP_DAY
    assert suggested_group(JUEVES - _dt.timedelta(days=90), JUEVES) == GROUP_WEEK
    assert suggested_group(_dt.date(2026, 1, 1), JUEVES) == GROUP_MONTH


# ── Reporte ──────────────────────────────────────────────────────────────


def test_los_dias_sin_ventas_salen_en_cero(catalog):
    """Antes el martes sin ventas desaparecía y el lunes quedaba junto al miércoles."""
    _venta(_a_las(_dt.date(2026, 9, 14)), 100, 60)
    _venta(_a_las(_dt.date(2026, 9, 16)), 50, 30)

    reporte = reports_service.build(_dt.date(2026, 9, 14), _dt.date(2026, 9, 16), GROUP_DAY)

    assert [row.label for row in reporte.rows] == ["14 sep", "15 sep", "16 sep"]
    assert [row.revenue for row in reporte.rows] == [100, 0, 50]
    assert reporte.rows[1].tickets == 0


def test_totales_utilidad_y_margen(catalog):
    _venta(_a_las(JUEVES, 10), 100, 60)
    _venta(_a_las(JUEVES, 18), 50, 30)

    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.revenue.value == 150
    assert reporte.tickets.value == 2
    assert reporte.avg_ticket.value == 75
    assert reporte.profit.value == 60
    assert reporte.margin_pct == pytest.approx(40)
    assert reporte.rows[0].profit == 60


def test_la_venta_de_las_23_59_cuenta_en_su_dia(catalog):
    _venta(_dt.datetime.combine(JUEVES, _dt.time(23, 59, 30)), 80, 40)

    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.revenue.value == 80


def test_semanas_empiezan_en_lunes_y_se_recortan_al_rango(catalog):
    _venta(_a_las(_dt.date(2026, 9, 2)), 10, 5)  # miércoles
    _venta(_a_las(_dt.date(2026, 9, 8)), 20, 10)  # martes de la semana siguiente

    reporte = reports_service.build(_dt.date(2026, 9, 2), _dt.date(2026, 9, 13), GROUP_WEEK)

    assert [row.label for row in reporte.rows] == ["31 ago", "7 sep"]
    assert reporte.rows[0].start == _dt.date(2026, 9, 2)  # no antes del rango
    assert reporte.rows[1].end == _dt.date(2026, 9, 13)
    assert [row.revenue for row in reporte.rows] == [10, 20]


def test_meses_en_espaniol(catalog):
    _venta(_a_las(_dt.date(2026, 8, 20)), 30, 10)

    reporte = reports_service.build(_dt.date(2026, 7, 15), _dt.date(2026, 9, 17), GROUP_MONTH)

    assert [row.label for row in reporte.rows] == ["jul 2026", "ago 2026", "sep 2026"]
    assert reporte.rows[1].revenue == 30


def test_se_compara_contra_el_periodo_anterior_de_la_misma_duracion(catalog):
    _venta(_a_las(_dt.date(2026, 9, 10)), 100, 50)  # 7 días antes
    _venta(_a_las(_dt.date(2026, 9, 15)), 150, 50)

    reporte = reports_service.build(_dt.date(2026, 9, 11), JUEVES)

    assert reporte.previous_from == _dt.date(2026, 9, 4)
    assert reporte.previous_to == _dt.date(2026, 9, 10)
    assert reporte.revenue.previous == 100
    assert reporte.revenue.change_pct == pytest.approx(50)
    assert reporte.profit.previous == 50


def test_sin_base_de_comparacion_no_hay_tendencia(catalog):
    _venta(_a_las(JUEVES), 100, 50)

    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.revenue.change_pct is None


def test_fechas_al_reves_se_acomodan(catalog):
    reporte = reports_service.build(JUEVES, _dt.date(2026, 9, 15))

    assert reporte.date_from == _dt.date(2026, 9, 15)
    assert reporte.date_to == JUEVES


def test_gastos_y_lo_que_queda(catalog):
    _venta(_a_las(JUEVES), 200, 120)
    with session_scope() as db:
        db.add(Expense(date=_a_las(JUEVES), description="LUZ", amount=30, category="Servicios"))
        db.add(Expense(date=_a_las(JUEVES - _dt.timedelta(days=40)), description="VIEJO", amount=999))

    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.expenses == 30
    assert reporte.net == 50


def test_mejor_dia_productos_y_formas_de_pago(catalog):
    _venta(_a_las(_dt.date(2026, 9, 15)), 40, 20, "tarjeta")
    _venta(_a_las(JUEVES), 120, 60)

    reporte = reports_service.build(_dt.date(2026, 9, 15), JUEVES)

    assert reporte.best_row.label == "17 sep"
    assert reporte.top_products[0].name == "REFRESCO"
    assert reporte.top_products[0].units == 4
    assert {pago.label for pago in reporte.payments} == {"Efectivo", "Tarjeta"}


def test_reporte_vacio(catalog):
    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.is_empty
    assert reporte.best_row is None
    assert reporte.margin_pct is None


def test_el_cajero_no_puede_ver_reportes(catalog):
    auth_service.create_user("JUANA", "5829", "cajero")
    auth_service.logout()
    auth_service.login("JUANA", "5829")

    with pytest.raises(PermissionDenied):
        reports_service.build(JUEVES, JUEVES)


def test_el_reporte_viaja_como_json(catalog):
    _venta(_a_las(JUEVES), 100, 50)
    reporte = reports_service.build(JUEVES, JUEVES)

    copia = SalesReport.from_json(reporte.to_json())

    assert copia == reporte


# ── CSV ──────────────────────────────────────────────────────────────────


def test_exportar_ventas_con_costo_y_utilidad(catalog, tmp_path):
    _venta(_a_las(JUEVES, 9), 100, 60, "tarjeta")
    _venta(_a_las(JUEVES - _dt.timedelta(days=3)), 10, 5)
    archivo = tmp_path / "ventas.csv"

    escritas = reports_service.export_sales_csv(str(archivo), JUEVES, JUEVES)

    with open(archivo, encoding="utf-8-sig", newline="") as handle:
        filas = list(csv.reader(handle))
    assert escritas == 1
    assert filas[0][:3] == ["Folio", "Fecha", "Hora"]
    assert filas[1][1:3] == ["2026-09-17", "09:00"]
    assert filas[1][4:9] == ["Tarjeta", "2", "100.00", "60.00", "40.00"]


# ── Devoluciones ─────────────────────────────────────────────────────────


def test_las_devoluciones_se_restan_de_las_ventas(caja):
    """"Ventas" tiene que ser dinero que el dueño de verdad se quedó."""
    from zyra.services import returns_service

    _venta(_a_las(JUEVES, 10), 100, 60)
    venta = _dt.datetime.combine(JUEVES, _dt.time(10))
    from zyra.data.database import session_scope
    from zyra.data.models import Sale

    with session_scope() as db:
        sale_id = db.query(Sale.id).filter(Sale.date == venta).scalar()
    linea = returns_service.sale_for_return(sale_id).lines[0]
    returns_service.register_refund(sale_id, {linea.sale_item_id: 1}, when=_a_las(JUEVES, 18))

    reporte = reports_service.build(JUEVES, JUEVES)

    assert reporte.refunds == 50.0  # una de las dos piezas
    assert reporte.revenue.value == 50.0
    assert reporte.gross_revenue == 100.0
    assert reporte.profit.value == 20.0  # 50 cobrado − 30 de costo
    assert reporte.rows[0].refunded == 50.0
    assert reporte.rows[0].net_revenue == 50.0
