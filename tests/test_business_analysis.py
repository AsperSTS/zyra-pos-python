"""Resumen útil, cifras conciliadas y gráfica con alternativa textual."""
from __future__ import annotations

import datetime as dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Sale
from zyra.services import (
    auth_service,
    expenses_service,
    insights_service,
    returns_service,
    sales_service,
)


def sale(caja, quantity=2):
    cart = sales_service.Cart()
    cart.add(caja.find_by_code('1001'), quantity)
    return sales_service.checkout(cart, 'efectivo', quantity * 20).sale_id


def test_resumen_descontando_devoluciones_y_gastos(caja):
    sale_id = sale(caja)
    line = returns_service.sale_for_return(sale_id).lines[0]
    returns_service.register_refund(sale_id, {line.sale_item_id: 1})
    expenses_service.add_expense('LUZ', 3)
    metrics = insights_service.headline_metrics(now=dt.datetime.now() + dt.timedelta(seconds=1))
    assert metrics.revenue == 20
    assert metrics.profit == 8
    assert metrics.net == 5
    assert metrics.avg_ticket == 20


def test_comparacion_de_igual_duracion_sin_ventas_futuras(caja):
    now = dt.datetime.now()
    recent, previous, future = sale(caja), sale(caja, 1), sale(caja)
    with session_scope() as db:
        db.get(Sale, recent).date = now - dt.timedelta(days=2)
        db.get(Sale, previous).date = now - dt.timedelta(days=59)
        db.get(Sale, future).date = now + dt.timedelta(days=2)
    overview = insights_service.overview(30, now=now)
    assert overview.metrics.revenue == 40
    assert overview.metrics.tickets == 1
    assert overview.revenue_change_pct == 100
    assert sum(c.revenue for c in overview.categories) == 40
    assert sum(c.share_pct for c in overview.categories) == pytest.approx(100)
    assert insights_service.BusinessOverview.from_dict(overview.to_dict()) == overview


def test_analisis_vacio_no_inventa_ventas(as_admin):
    overview = insights_service.overview()
    assert overview.metrics.revenue == 0
    assert overview.revenue_change_pct is None
    assert overview.categories == []


def test_cajero_no_puede_obtener_el_analisis(as_admin):
    auth_service.create_user('CAJERO', '7391')
    auth_service.login('CAJERO', '7391')
    with pytest.raises(auth_service.PermissionDenied):
        insights_service.overview()


@pytest.mark.parametrize('days', [0, -1, 17, True, '30'])
def test_rechaza_periodos_no_admitidos(as_admin, days):
    with pytest.raises(ValueError):
        insights_service.overview(days)


def test_dona_con_porcentajes_y_leyenda_completa(qapp):
    from zyra.services.dashboard_service import CategoryShare
    from zyra.ui.widgets.charts import CategoryDonut

    widget = CategoryDonut()
    widget.resize(240, 280)
    widget.show()
    widget.set_categories([CategoryShare('FERRETERÍA Y UTENSILIOS PARA EL HOGAR', 75, 75),
                           CategoryShare('OTRAS', 25, 25)])
    qapp.processEvents()
    assert len(widget.canvas.fig.axes[0].patches) == 2
    assert '75.0%' in widget.accessibleDescription()
    assert 'FERRETERÍA Y UTENSILIOS PARA EL HOGAR' in widget.accessibleDescription()
    widget.set_categories([])
    assert not widget.canvas.fig.axes[0].patches
    assert any(t.get_text() == 'Sin ventas' for t in widget.canvas.fig.axes[0].texts)
    widget.close()


def test_resumen_muestra_recomendacion_y_conserva_encabezado(caja, qapp):
    from zyra.ui.views.insights import InsightsView
    sale(caja)
    view = InsightsView()
    view.show()
    view.refresh()
    qapp.processEvents()
    assert view.title == 'Análisis del negocio'
    assert view.recommendation_card.title_label.text() == 'Siguiente decisión'
    assert view.recommendation_card.title_label.isVisible()
    assert view.category_donut.accessibleDescription()
    view.close()


def test_recomendacion_de_gastos_considera_las_devoluciones(caja):
    sale_id = sale(caja)
    line = returns_service.sale_for_return(sale_id).lines[0]
    returns_service.register_refund(sale_id, {line.sale_item_id: 1})
    expenses_service.add_expense("LUZ", 10)
    findings = insights_service._expenses_vs_profit(dt.datetime.now() - dt.timedelta(days=30))
    assert len(findings) == 1
    assert findings[0].severity == insights_service.SEVERITY_CRITICAL
    assert findings[0].impact == 2
