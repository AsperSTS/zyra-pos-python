"""Ranking y evolución netos, autorización y selección estable."""

from __future__ import annotations

import datetime as dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Product, Refund, Sale
from zyra.services import auth_service, dashboard_service, returns_service, sales_service


def sell(caja, code="1001", quantity=2):
    cart = sales_service.Cart()
    cart.add(caja.find_by_code(code), quantity)
    return sales_service.checkout(cart, "efectivo", 1000).sale_id


def test_codigos_alternos_conciliados_con_stock_y_costo_historico(caja):
    product = caja.find_by_code("1001")
    caja.add_barcode(product.id, "ALTERNATIVO")
    sell(caja)
    sell(caja, "ALTERNATIVO", 1)
    with session_scope() as db:
        db.get(Product, product.id).cost_price = 99
    data = dashboard_service.load(now=dt.datetime.now() + dt.timedelta(seconds=1))
    assert len(data.top_products) == 1
    row = data.top_products[0]
    assert (row.product_id, row.units, row.revenue, row.profit, row.stock) == (product.id, 3, 60, 24, 7)
    assert sum(p.value for p in row.evolution) == pytest.approx(row.revenue)
    assert dashboard_service.DashboardData.from_dict(data.to_dict()) == data


def test_devolucion_de_venta_anterior_e_inactivo_conservan_valores_negativos(caja):
    sale_id = sell(caja)
    line = returns_service.sale_for_return(sale_id).lines[0]
    refund = returns_service.register_refund(sale_id, {line.sale_item_id: 1})
    now = dt.datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)
    with session_scope() as db:
        db.get(Sale, sale_id).date = now - dt.timedelta(days=3)
        db.query(Refund).filter(Refund.sale_id == sale_id).one().date = now - dt.timedelta(hours=1)
        db.get(Product, line.product_id).active = False
    data = dashboard_service.load(now=now)
    row = data.top_products[0]
    assert row.active is False
    assert (row.units, row.revenue, row.profit) == (-1, -20, -8)
    assert sum(p.value for p in row.evolution) == -20
    assert data.revenue.value == -20
    assert refund is not None


@pytest.mark.parametrize("period", ["hoy", "semana", "mes", "anio"])
def test_evolucion_concilia_en_cada_periodo(caja, period):
    sell(caja)
    data = dashboard_service.load(period, now=dt.datetime.now() + dt.timedelta(seconds=1))
    assert sum(p.revenue for p in data.top_products) == data.revenue.value
    for product in data.top_products:
        assert sum(p.value for p in product.evolution) == pytest.approx(product.revenue)


def test_cajero_sin_utilidad_en_respuesta_ni_interfaz(caja, qapp):
    from zyra.ui.views.dashboard import DashboardView

    sell(caja)
    auth_service.create_user("CAJERO", "7391")
    auth_service.login("CAJERO", "7391")
    data = dashboard_service.load(now=dt.datetime.now() + dt.timedelta(seconds=1))
    assert data.profit is None
    assert all(row.profit is None for row in data.top_products)
    assert all(row["profit"] is None for row in data.to_dict()["top_products"])
    view = DashboardView()
    view.refresh()
    assert view.tbl_top.isColumnHidden(3)
    assert "utilidad" not in view.lbl_product_totals.text()
    assert "Utilidad" not in view.tbl_top.item(0, 2).toolTip()
    view.close()


def test_seleccion_por_identidad_al_refrescar_y_vacio(caja, qapp):
    from zyra.ui.views.dashboard import DashboardView

    sell(caja, quantity=1)
    sell(caja, "1002", 1)
    view = DashboardView()
    view.refresh()
    assert view.tabs.tabText(1) == "Productos más vendidos"
    view.cmb_product.setCurrentIndex(1)
    selected = view.cmb_product.currentData()
    view.tbl_top.setCurrentCell(1, 0)
    sell(caja, "1002", 1)
    view.refresh()
    assert view.cmb_product.currentData() == selected
    assert view.tbl_top.currentRow() == 0
    assert view.product_canvas.accessibleDescription()
    with session_scope() as db:
        for sale in db.query(Sale).all():
            sale.date = dt.datetime.now() - dt.timedelta(days=2)
    view.refresh()
    assert view.tbl_top.rowCount() == 0
    assert not view.cmb_product.isEnabled()
    assert view.cmb_product.currentData() is None
    assert not view.product_canvas._bar_values
    view.close()


def test_nombres_iguales_no_fusionan_productos_y_unidades_se_separan(caja, qapp):
    from zyra.ui.views.dashboard import DashboardView

    with session_scope() as db:
        products = db.query(Product).order_by(Product.id).all()
        products[1].name = products[0].name
        products[1].unit = "GRANEL"
    sell(caja, quantity=1)
    sell(caja, "1002", 0.5)
    view = DashboardView()
    view.refresh()
    rows = view._data.top_products
    assert len(rows) == 2
    assert rows[0].name == rows[1].name
    assert rows[0].product_id != rows[1].product_id
    assert "1 pzas" in view.lbl_product_totals.text()
    assert "0.5 granel" in view.lbl_product_totals.text()
    view.close()


def test_ranking_limitado_y_desempate_estables(caja):
    for index in range(6):
        code = f"EXTRA-{index}"
        caja.create_product({"barcode": code, "name": code, "sale_price": 10,
                             "cost_price": 5, "stock": 2})
        sell(caja, code, 1)
    data = dashboard_service.load(now=dt.datetime.now() + dt.timedelta(seconds=1))
    assert len(data.top_products) == 5
    assert sum(p.revenue for p in data.top_products) == 50
    assert data.revenue.value == 60
    ids = [p.product_id for p in data.top_products]
    assert ids == sorted(ids)


def test_dashboard_rechaza_lectura_sin_sesion(db):
    with pytest.raises(auth_service.PermissionDenied):
        dashboard_service.load()


@pytest.mark.parametrize("width,height", [(940, 620), (1280, 720), (1366, 768), (1920, 1080)])
def test_pestanas_de_productos_sin_desbordes(caja, qapp, width, height):
    from zyra.ui.debug.overflow import find_overflow
    from zyra.ui.style import apply_palette
    from zyra.ui.views.dashboard import DashboardView

    sell(caja)
    with session_scope() as db:
        product = db.query(Product).filter(Product.barcode == "1001").one()
        product.name = "PRODUCTO CON NOMBRE MUY LARGO " * 8
    apply_palette(qapp)
    view = DashboardView()
    view.resize(width, height)
    view.show()
    view.refresh()
    view.tabs.setCurrentIndex(1)
    for index in range(view.breakdown_tabs.count()):
        view.breakdown_tabs.setCurrentIndex(index)
        for _ in range(4):
            qapp.processEvents()
        assert not find_overflow(view)
    view.close()
