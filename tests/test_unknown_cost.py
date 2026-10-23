"""Paso 3.3: costo opcional (NULL = desconocido), último costo sugerido y utilidad conocida.

Lo que protegen:
* Un costo desconocido NUNCA se vuelve 0: una línea sin costo no aporta utilidad (ni 100 % falso).
* La utilidad de reportes/resumen sale solo de líneas con costo conocido, y se informa qué parte de lo vendido está cubierta.
* Se sugiere el último costo conocido de un artículo ya visto, y una devolución sin costo no inventa uno.
"""

from __future__ import annotations

import datetime as dt

from zyra.data.database import session_scope
from zyra.data.models import SaleItem
from zyra.services import catalog_service, returns_service, sales_service
from zyra.services.financial_summary import cost_coverage_pct, period_totals


def _vender_comun(nombre, precio, cantidad=1.0, costo=None):
    row = catalog_service.quick_create(nombre, precio, cost_price=costo, require_cost=False, stock=10.0)
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale(row.barcode), cantidad)
    return row, sales_service.checkout(cart, "efectivo", cart.total)


def _rango():
    ahora = dt.datetime.now()
    return ahora - dt.timedelta(hours=1), ahora + dt.timedelta(hours=1)


def test_producto_sin_costo_queda_desconocido_no_cero(caja):
    row = catalog_service.quick_create("TORTILLA", 30.0, cost_price=None, require_cost=False)
    assert row.cost_known is False
    assert row.margin_pct is None
    assert catalog_service.find_for_sale(row.barcode).cost_known is False


def test_linea_sin_costo_no_aporta_utilidad(caja):
    _vender_comun("TORTILLA", 30.0, 1.0)  # sin costo
    caja_venta = sales_service.Cart()
    caja_venta.add(catalog_service.find_for_sale("1001"), 1.0)  # 20.00 con costo 12.00
    sales_service.checkout(caja_venta, "efectivo", caja_venta.total)
    with session_scope() as db:
        t = period_totals(db, *_rango())
        linea = db.query(SaleItem).filter(SaleItem.name == "TORTILLA").one()
        assert linea.unit_cost is None and linea.profit is None
    assert t["gross_revenue"] == 50.0
    assert (t["unknown_revenue"], t["known_revenue"]) == (30.0, 20.0)
    assert t["profit"] == 8.0  # solo la línea con costo; nunca 38.00
    assert cost_coverage_pct(50.0, 30.0) == 40.0


def test_cobertura_sin_ventas_es_none():
    assert cost_coverage_pct(0.0, 0.0) is None


def test_devolver_una_linea_sin_costo_no_inventa_costo(caja):
    _, venta = _vender_comun("TORTILLA", 30.0, 2.0)
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    assert renglon.unit_cost is None
    devolucion = returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1})
    assert devolucion.total == 30.0
    with session_scope() as db:
        t = period_totals(db, *_rango())
    assert (t["gross_revenue"], t["revenue"]) == (60.0, 30.0)  # 60 vendidos, 30 devueltos
    assert t["profit"] == 0.0  # sin costo conocido no hay utilidad que contar


def test_ultimo_costo_se_sugiere_por_nombre(caja):
    assert catalog_service.last_known_cost("JAMON") is None
    catalog_service.quick_create("JAMON", 50.0, cost_price=31.5, require_cost=False)
    assert catalog_service.last_known_cost("jamon") == 31.5  # sin importar mayúsculas


def test_ultimo_costo_sale_de_ventas_si_no_hay_producto(caja):
    _vender_comun("QUESO", 80.0, 1.0, costo=None)
    assert catalog_service.last_known_cost("QUESO") is None  # nunca se supo
    with session_scope(write=True) as db:
        db.query(SaleItem).filter(SaleItem.name == "QUESO").one().unit_cost = 44.0
    assert catalog_service.last_known_cost("QUESO") == 44.0


def test_exigir_costo_sigue_funcionando_si_se_pide(caja):
    import pytest

    with pytest.raises(Exception):
        catalog_service.quick_create("PAN", 10.0, cost_price=None, require_cost=True)


def test_carrito_con_costo_desconocido(caja):
    row = catalog_service.quick_create("TORTILLA", 30.0, require_cost=False, stock=5.0)
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale(row.barcode), 2.0)
    assert [line.cost for line in cart.lines] == [None]
    assert cart.total == 60.0
