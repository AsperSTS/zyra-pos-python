"""Paso 3.5: el producto común aprende de lo vendido, y "¿lo hago producto?" junta su historial.

Lo que protegen:
* Algo vendido sin registrar (las 3,295 líneas comunes de Eleventa) devuelve su último precio de LISTA y costo conocido.
* Se propone hacerlo producto solo desde la 3.ª vez, por nombre sin importar mayúsculas, y nunca si ya existe.
* Al hacerlo producto las ventas anteriores se enlazan al nuevo (sin cambiar lo que se vendió) y los totales no se mueven.
"""

from __future__ import annotations

import datetime as dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Sale, SaleItem
from zyra.services import catalog_service, sales_service
from zyra.services.catalog_service import CatalogError
from zyra.services.financial_summary import period_totals


def _linea_comun(nombre, precio=10.0, costo=None, cantidad=1.0, lista=None, dia=0):
    """Una venta cuya línea no tiene producto de catálogo, como las importadas de Eleventa."""
    with session_scope(write=True) as db:
        fecha = dt.datetime.now() - dt.timedelta(days=dia)
        venta = Sale(date=fecha, total=precio * cantidad, payment=precio * cantidad, folio=(db.query(Sale).count() + 1))
        db.add(venta)
        db.flush()
        db.add(SaleItem(sale_id=venta.id, product_id=None, code="", name=nombre, quantity=cantidad,
                        list_price=lista if lista is not None else precio, unit_price=precio, unit_cost=costo,
                        subtotal=precio * cantidad))


def test_lo_nunca_vendido_no_tiene_historia(caja):
    assert catalog_service.sale_history("BOLSA DE REGALO") is None
    assert catalog_service.sale_history("") is None


def test_aprende_el_ultimo_precio_y_costo(caja):
    _linea_comun("BOLSA DE REGALO", 10.0, 4.0, dia=5)
    _linea_comun("BOLSA DE REGALO", 12.0, None, dia=1)  # la más reciente no trae costo: se queda el último conocido
    h = catalog_service.sale_history("bolsa de regalo")  # sin importar mayúsculas
    assert (h.name, h.times_sold, h.unregistered, h.last_price, h.last_cost) == ("BOLSA DE REGALO", 2, 2, 12.0, 4.0)


def test_aprende_el_precio_de_lista_no_el_del_descuento(caja):
    _linea_comun("MOÑO", precio=8.0, lista=10.0)
    assert catalog_service.sale_history("MOÑO").last_price == 10.0


def test_cuenta_aparte_lo_vendido_sin_registrar(caja):
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 1.0)
    sales_service.checkout(cart, "efectivo", cart.total)  # REFRESCO ya registrado
    _linea_comun("REFRESCO", 20.0)
    h = catalog_service.sale_history("REFRESCO")
    assert (h.times_sold, h.unregistered) == (2, 1)


def test_se_propone_hacerlo_producto_desde_la_tercera_vez(caja):
    _linea_comun("CINTA", 5.0, 2.0)
    _linea_comun("Cinta", 5.0, 2.0)  # otra mayúscula: es lo mismo
    assert catalog_service.promotion_candidates() == []
    _linea_comun("CINTA", 6.0, 2.0)
    [c] = catalog_service.promotion_candidates()
    assert (c.name, c.times_sold, c.last_price, c.last_cost) == ("CINTA", 3, 6.0, 2.0)


def test_los_candidatos_van_de_mas_a_menos_vendidos_y_excluyen_lo_registrado(caja):
    for _ in range(3):
        _linea_comun("REFRESCO", 20.0)  # ya existe en el catálogo
        _linea_comun("PILA", 15.0)
    for _ in range(5):
        _linea_comun("LISTON", 3.0)
    assert [c.name for c in catalog_service.promotion_candidates()] == ["LISTON", "PILA"]
    assert [c.name for c in catalog_service.promotion_candidates(min_count=5)] == ["LISTON"]


def test_hacerlo_producto_usa_lo_aprendido_y_junta_el_historial(caja):
    for dia in (3, 2, 1):
        _linea_comun("CINTA", 5.0, 2.0, cantidad=2.0, dia=dia)
    with session_scope() as db:
        antes = period_totals(db, dt.datetime.now() - dt.timedelta(days=10), dt.datetime.now() + dt.timedelta(hours=1))
    producto = catalog_service.promote_to_product("cinta")
    assert (producto.name, producto.sale_price, producto.cost_price, producto.stock) == ("CINTA", 5.0, 2.0, 0.0)
    with session_scope() as db:
        assert {l.product_id for l in db.query(SaleItem).filter(SaleItem.name == "CINTA")} == {producto.id}
        assert db.query(SaleItem).filter(SaleItem.name == "CINTA").first().name == "CINTA"  # el snapshot sigue igual
        despues = period_totals(db, dt.datetime.now() - dt.timedelta(days=10), dt.datetime.now() + dt.timedelta(hours=1))
    assert despues["revenue"] == antes["revenue"] and despues["profit"] == antes["profit"]
    assert catalog_service.promotion_candidates(min_count=1) == []
    assert catalog_service.sale_history("CINTA").unregistered == 0


def test_promover_puede_cambiar_precio_y_costo(caja):
    _linea_comun("CINTA", 5.0, 2.0)
    p = catalog_service.promote_to_product("CINTA", sale_price=7.0, cost_price=3.0)
    assert (p.sale_price, p.cost_price) == (7.0, 3.0)


def test_promover_sin_costo_conocido_lo_deja_desconocido(caja):
    _linea_comun("CINTA", 5.0, None)
    p = catalog_service.promote_to_product("CINTA")
    assert p.cost_known is False


def test_promover_rechaza_lo_imposible(caja):
    with pytest.raises(CatalogError, match="nunca se ha vendido"):
        catalog_service.promote_to_product("FANTASMA")
    _linea_comun("CINTA", 5.0)
    catalog_service.promote_to_product("CINTA")
    with pytest.raises(CatalogError, match="Ya existe"):
        catalog_service.promote_to_product("CINTA")


def test_crear_producto_comun_a_mano_tambien_junta_el_historial(caja):
    _linea_comun("CINTA", 5.0, 2.0)
    _linea_comun("CINTA", 5.0, 2.0)
    row = catalog_service.quick_create("cinta", 5.0, cost_price=2.0)
    with session_scope() as db:
        assert {l.product_id for l in db.query(SaleItem).filter(SaleItem.name == "CINTA")} == {row.id}


def test_no_junta_lo_de_otro_nombre(caja):
    _linea_comun("CINTA ROJA", 5.0)
    catalog_service.quick_create("CINTA", 5.0, cost_price=2.0)
    with session_scope() as db:
        assert db.query(SaleItem).filter(SaleItem.name == "CINTA ROJA").one().product_id is None


def test_el_dialogo_prellena_precio_y_costo_aprendidos(caja, qapp):
    from zyra.ui.dialogs import QuickProductDialog

    for _ in range(3):
        _linea_comun("CINTA", 5.5, 2.25)
    dialogo = QuickProductDialog(initial_name="cinta")
    assert (dialogo.inp_price.value(), dialogo.inp_cost.value()) == (5.5, 2.25)
    assert "Ya vendiste 3" in dialogo.lbl_margin.text() and "ya es hora" in dialogo.lbl_margin.text()
    dialogo.close()
