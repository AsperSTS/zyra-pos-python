"""Las pantallas comparten cifras, límites y una instantánea sin bloquear ventas."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func

from zyra.core.periods import date_window, rolling_window, window_for
from zyra.data.database import session_scope
from zyra.data.models import (
    Expense,
    Loan,
    LoanPayment,
    Product,
    Refund,
    RefundItem,
    Sale,
    SaleItem,
)
from zyra.services import auth_service, dashboard_service, insights_service, reports_service
from zyra.services.financial_summary import period_totals, read_scope

NOW = dt.datetime(2026, 9, 17, 11)


def _sale(when, total=72, method="efectivo"):
    with session_scope() as db:
        products = db.query(Product).order_by(Product.id).all()
        sale = Sale(date=when, total=total, payment=total, payment_method=method)
        db.add(sale)
        db.flush()
        lines = [
            SaleItem(
                sale_id=sale.id,
                product_id=products[0].id,
                quantity=2.5,
                unit_price=20,
                unit_cost=12,
                subtotal=50,
            ),
            SaleItem(
                sale_id=sale.id,
                product_id=products[1].id,
                quantity=2,
                unit_price=15,
                unit_cost=9,
                subtotal=30,
            ),
        ]
        db.add_all(lines)
        db.flush()
        return sale.id, [line.id for line in lines]


def _refund(sale, when, total=36, cost=24.01):
    with session_scope() as db:
        refund = Refund(sale_id=sale[0], date=when, total=total, cost=cost)
        db.add(refund)
        db.flush()
        for line_id, quantity in zip(sale[1], (1.25, 1), strict=True):
            line = db.get(SaleItem, line_id)
            db.add(
                RefundItem(
                    refund_id=refund.id,
                    sale_item_id=line.id,
                    product_id=line.product_id,
                    quantity=quantity,
                    unit_price=line.unit_price,
                    unit_cost=line.unit_cost,
                    subtotal=quantity * line.unit_price,
                )
            )


def test_descuentos_devoluciones_granel_y_costos_historicos_concilian(catalog):
    sale = _sale(NOW.replace(hour=9))
    _refund(sale, NOW.replace(hour=10))
    with session_scope() as db:
        db.query(Product).update({Product.cost_price: 999})
        db.add(Expense(date=NOW.replace(hour=10), description="LUZ", amount=5))
    dashboard = dashboard_service.load("hoy", NOW)
    report = reports_service.build(
        NOW.date(), NOW.date(), now=NOW, preset=reports_service.PRESET_TODAY
    )
    overview = insights_service.overview(7, now=NOW)
    for revenue, profit, average in (
        (dashboard.revenue.value, dashboard.profit.value, dashboard.avg_ticket.value),
        (report.revenue.value, report.profit.value, report.avg_ticket.value),
        (overview.metrics.revenue, overview.metrics.profit, overview.metrics.avg_ticket),
    ):
        assert revenue == pytest.approx(36)
        assert profit == pytest.approx(12.01)
        assert average == pytest.approx(36)
    assert dashboard.items_sold == pytest.approx(2.25)
    assert report.net == overview.metrics.net == pytest.approx(7.01)
    assert dashboard.refunds == report.refunds == overview.metrics.refunds == 36
    assert sum(row.net_revenue for row in report.rows) == pytest.approx(36)
    assert sum(row.profit for row in report.rows) == pytest.approx(12.01)
    for data in (dashboard, report):
        assert sum(row.revenue for row in data.top_products) == pytest.approx(36)
        assert sum(row.profit for row in data.top_products) == pytest.approx(12.01)
        assert sum(row.total for row in data.payments) == pytest.approx(36)
    assert sum(row.revenue for row in dashboard.categories) == pytest.approx(72)
    assert sum(row.revenue for row in overview.categories) == pytest.approx(72)
    assert dashboard_service.DashboardData.from_dict(dashboard.to_dict()) == dashboard
    assert reports_service.SalesReport.from_dict(report.to_dict()) == report
    assert insights_service.BusinessOverview.from_dict(overview.to_dict()) == overview


def test_devolucion_de_venta_antigua_no_desaparece_en_periodo_sin_tickets(catalog):
    old = _sale(NOW - dt.timedelta(days=40))
    _refund(old, NOW.replace(hour=10))
    dashboard = dashboard_service.load("hoy", NOW)
    report = reports_service.build(NOW.date(), NOW.date(), now=NOW)
    metrics = insights_service.headline_metrics(7, now=NOW)
    assert dashboard.revenue.value == report.revenue.value == metrics.revenue == -36
    assert dashboard.profit.value == report.profit.value == pytest.approx(-11.99)
    assert dashboard.tickets.value == report.tickets.value == metrics.tickets == 0
    assert dashboard.avg_ticket.value == report.avg_ticket.value == metrics.avg_ticket == 0
    assert dashboard.items_sold == -2.25
    assert not dashboard.is_empty and not report.is_empty
    assert sum(point.value for point in dashboard.series) == -36
    assert sum(row.net_revenue for row in report.rows) == -36
    assert dashboard.categories == [] and dashboard.recent_sales == []
    assert dashboard.busiest_hour == ""
    assert dashboard.payments[0].share_pct is None
    assert dashboard.margin_pct is report.margin_pct is metrics.margin_pct is None
    assert reports_service.SalesReport.from_dict(report.to_dict()) == report


def test_no_inventa_porcentajes_si_un_metodo_tiene_saldo_negativo(catalog):
    _refund(_sale(NOW - dt.timedelta(days=40)), NOW.replace(hour=10))
    _sale(NOW.replace(hour=9), total=100, method="tarjeta")
    data = dashboard_service.load("hoy", NOW)
    assert data.revenue.value == 64
    assert {row.method: row.total for row in data.payments} == {
        "efectivo": -36,
        "tarjeta": 100,
    }
    assert all(row.share_pct is None for row in data.payments)


def test_inicio_incluido_fin_excluido_y_futuro_excluido(catalog):
    start = NOW.replace(hour=0)
    old = _sale(start - dt.timedelta(days=40))
    _sale(start)
    _refund(old, start, total=10)
    _sale(NOW)
    _refund(old, NOW, total=20)
    _sale(NOW + dt.timedelta(seconds=1))
    dashboard = dashboard_service.load("hoy", NOW)
    report = reports_service.build(NOW.date(), NOW.date(), now=NOW)
    metrics = insights_service.headline_metrics(7, now=NOW)
    assert dashboard.revenue.value == report.revenue.value == metrics.revenue == 62
    assert dashboard.tickets.value == report.tickets.value == metrics.tickets == 1
    assert len(dashboard.recent_sales) == 1
    assert sum(point.value for point in dashboard.series) == 62
    assert sum(row.net_revenue for row in report.rows) == 62


@pytest.mark.parametrize(
    "period,preset",
    [
        ("hoy", reports_service.PRESET_TODAY),
        ("mes", reports_service.PRESET_THIS_MONTH),
        ("anio", reports_service.PRESET_THIS_YEAR),
    ],
)
def test_comparaciones_calendario_compartidas(catalog, period, preset):
    window = window_for(period, NOW)
    _sale(window.previous_start, total=100)
    _sale(window.previous_end, total=900)
    _sale(NOW.replace(hour=9), total=150)
    data = dashboard_service.load(period, NOW)
    report = reports_service.build(window.start.date(), NOW.date(), now=NOW, preset=preset)
    assert report.window == data.window
    assert report.revenue == data.revenue
    assert data.revenue.previous == 100
    # Un año anterior con ventas en un solo mes no es comparable (ver tests/test_dashboard_comparison.py): sin porcentaje.
    assert data.revenue.change_pct == (None if period == "anio" else 50)


@pytest.mark.parametrize("days", [7, 30, 90, 365])
def test_analisis_y_reporte_usan_los_mismos_dias_y_hora(catalog, days):
    window = rolling_window(days, NOW)
    _sale(window.start, total=100)
    _sale(window.previous_start, total=50)
    _sale(window.previous_end, total=900)
    overview = insights_service.overview(days, now=NOW)
    report = reports_service.build(window.start.date(), NOW.date(), now=NOW)
    assert report.window == overview.window
    assert report.revenue.value == overview.metrics.revenue == 100
    # Con un solo mes de historia el período anterior de 90 o 365 días no es comparable: ninguno de los dos muestra porcentaje.
    esperado = None if days >= 90 else 100
    assert report.revenue.change_pct == overview.revenue_change_pct == esperado


def test_fin_de_anio_bisiesto_no_invade_el_actual():
    window = window_for("anio", dt.datetime(2024, 12, 31, 23, 59))
    assert window.previous_end == window.start


@pytest.mark.parametrize(
    "period,preset",
    [
        ("hoy", reports_service.PRESET_TODAY),
        ("mes", reports_service.PRESET_THIS_MONTH),
        ("anio", reports_service.PRESET_THIS_YEAR),
    ],
)
def test_base_anterior_negativa_no_invierte_la_flecha_de_mejora(catalog, period, preset):
    window = window_for(period, NOW)
    old = _sale(window.previous_start - dt.timedelta(days=40))
    _refund(old, window.previous_start + dt.timedelta(hours=9))
    _sale(NOW.replace(hour=9), total=100)
    dashboard = dashboard_service.load(period, NOW)
    report = reports_service.build(window.start.date(), NOW.date(), now=NOW, preset=preset)
    assert dashboard.revenue.previous == report.revenue.previous == -36
    assert dashboard.revenue.value == report.revenue.value == 100
    assert dashboard.revenue.change_pct is report.revenue.change_pct is None


def test_hallazgo_no_recomienda_un_producto_por_ventas_futuras(catalog):
    _sale(NOW + dt.timedelta(seconds=1), total=1000)
    assert insights_service._top_earner(rolling_window(7, NOW).start, now=NOW) == []


def test_detalle_con_solo_devoluciones_no_es_fila_vacia(catalog, qapp, monkeypatch):
    from PySide6.QtGui import QColor

    from zyra.config.theme import DANGER
    from zyra.ui.views.reports import ReportsView

    _refund(_sale(NOW - dt.timedelta(days=40)), NOW.replace(hour=10))
    report = reports_service.build(NOW.date(), NOW.date(), now=NOW)
    monkeypatch.setattr(reports_service, "build", lambda *args, **kwargs: report)
    view = ReportsView()
    view.refresh()
    assert view.tbl_detail.item(0, 2).text() == "-$36.00"
    assert view.tbl_detail.item(0, 5).foreground().color() == QColor(DANGER)
    assert view.tbl_detail.item(0, 6).text() == "—"
    view.close()


@pytest.mark.parametrize("now", ["2026-09-17", dt.datetime.now(dt.UTC)])
def test_rechaza_relojes_invalidos(now):
    with pytest.raises(ValueError, match="hora local"):
        window_for("hoy", now)


def test_rechaza_preset_con_fechas_incompatibles(as_admin):
    with pytest.raises(ValueError, match="no corresponden"):
        reports_service.build(
            NOW.date() - dt.timedelta(days=1),
            NOW.date(),
            now=NOW,
            preset=reports_service.PRESET_TODAY,
        )


def test_rango_futuro_no_incluye_transacciones_futuras(catalog):
    tomorrow = NOW.date() + dt.timedelta(days=1)
    _sale(NOW + dt.timedelta(days=1))
    report = reports_service.build(tomorrow, tomorrow, now=NOW)
    assert report.is_empty
    assert report.window.start == report.window.end
    assert date_window(tomorrow, tomorrow, now=NOW) == report.window


def test_fiado_y_abonos_no_duplican_ventas(catalog):
    sale, _ = _sale(NOW.replace(hour=9), method="fiado")
    with session_scope() as db:
        loan = Loan(
            customer_name="CLIENTE",
            amount=72,
            amount_paid=20,
            sale_id=sale,
            date_issued=NOW.replace(hour=9),
        )
        independent = Loan(
            customer_name="PRÉSTAMO",
            amount=300,
            amount_paid=100,
            date_issued=NOW.replace(hour=9),
        )
        db.add_all([loan, independent])
        db.flush()
        db.add_all(
            [
                LoanPayment(loan_id=loan.id, amount=20, date=NOW.replace(hour=10)),
                LoanPayment(loan_id=independent.id, amount=100, date=NOW.replace(hour=10)),
            ]
        )
    data = dashboard_service.load("hoy", NOW)
    assert data.revenue.value == 72
    assert data.tickets.value == 1
    assert data.payments[0].total == 72
    assert insights_service.headline_metrics(7, now=NOW).revenue == 72


def test_servicios_publicos_exigen_sesion_y_permisos(as_admin):
    auth_service.logout()
    with pytest.raises(auth_service.PermissionDenied):
        dashboard_service.load()
    auth_service.login("ADMIN", "1234")
    auth_service.create_user("CAJERO", "7391")
    auth_service.login("CAJERO", "7391")
    for function in (
        insights_service.overview,
        insights_service.headline_metrics,
        insights_service.all_insights,
    ):
        with pytest.raises(auth_service.PermissionDenied):
            function()
    with pytest.raises(auth_service.PermissionDenied):
        reports_service.build(NOW.date(), NOW.date(), now=NOW)
    assert dashboard_service.load(now=NOW).profit is None


def test_lectura_concurrente_conserva_instantanea_y_permite_escribir(catalog):
    from concurrent.futures import ThreadPoolExecutor

    _sale(NOW.replace(hour=9))
    with read_scope() as db:
        # Este SELECT fija la instantánea; la siguiente venta debe confirmar sin esperar.
        assert db.query(func.sum(Sale.total)).scalar() == 72
        with ThreadPoolExecutor(max_workers=1) as worker:
            worker.submit(_sale, NOW.replace(hour=10)).result(timeout=5)
        assert period_totals(db, NOW.replace(hour=0), NOW)["revenue"] == 72
    with read_scope() as db:
        assert period_totals(db, NOW.replace(hour=0), NOW)["revenue"] == 144
