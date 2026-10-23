"""Devoluciones.

Lo que protegen: que no se pueda devolver más de lo que se llevó, que la
mercancía vuelva al inventario, que el efectivo salga del cajón (para que el
corte cuadre) y que en un fiado se baje la deuda en vez de entregar dinero.
"""

from __future__ import annotations

import datetime as _dt

import pytest

from zyra.services import cash_service, loans_service, returns_service, sales_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.returns_service import ReturnError


def _vender(caja, codigo="1001", cantidad=3.0, metodo="efectivo", cliente=""):
    cart = sales_service.Cart()
    cart.add(caja.find_for_sale(codigo), cantidad)
    return sales_service.checkout(cart, metodo, cart.total if metodo == "efectivo" else 0.0, cliente)


def test_devolver_una_pieza_de_tres(caja):
    venta = _vender(caja)
    antes = caja.find_for_sale("1001").stock
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    devolucion = returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1}, reason="No le gustó")

    assert devolucion.total == 20.0
    assert caja.find_for_sale("1001").stock == antes + 1
    restante = returns_service.sale_for_return(venta.sale_id).lines[0]
    assert restante.refunded == 1
    assert restante.available == 2


def test_no_se_puede_devolver_mas_de_lo_que_se_llevo(caja):
    venta = _vender(caja, cantidad=2.0)
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    with pytest.raises(ReturnError, match="sólo quedan"):
        returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 3})


def test_ni_en_dos_devoluciones(caja):
    venta = _vender(caja, cantidad=2.0)
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]
    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 2})

    with pytest.raises(ReturnError):
        returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1})


def test_mercancia_rota_no_vuelve_al_inventario(caja):
    venta = _vender(caja)
    antes = caja.find_for_sale("1001").stock
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1}, restock=False, reason="Venía rota")

    assert caja.find_for_sale("1001").stock == antes


def test_el_efectivo_sale_del_cajon(caja):
    """Si no saliera, el corte marcaría un sobrante al final del día."""
    venta = _vender(caja)
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1})

    turno = cash_service.current_session()
    salidas = [m for m in turno.movements if m.amount == 20.0]
    assert salidas and "Devolución" in salidas[0].reason


def test_en_un_fiado_se_baja_la_deuda(caja):
    venta = _vender(caja, cantidad=2.0, metodo="fiado", cliente="DOÑA MARY")
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1})

    credito = next(c for c in loans_service.list_pending() if c.customer_name == "DOÑA MARY")
    assert credito.pending == 20.0


def test_devolver_todo_un_fiado_lo_liquida(caja):
    venta = _vender(caja, cantidad=1.0, metodo="fiado", cliente="DON LUIS")
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]

    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1})

    assert not any(c.customer_name == "DON LUIS" for c in loans_service.list_pending())


def test_totales_para_el_reporte(caja):
    venta = _vender(caja)
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]
    returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 2})

    hoy = _dt.date.today()
    total, costo = returns_service.refunded_totals(
        _dt.datetime.combine(hoy, _dt.time.min), _dt.datetime.combine(hoy, _dt.time.max)
    )

    assert (total, costo) == (40.0, 24.0)
    assert returns_service.refunds_by_day(
        _dt.datetime.combine(hoy, _dt.time.min), _dt.datetime.combine(hoy, _dt.time.max)
    )[hoy] == (40.0, 24.0)


def test_el_cajero_no_puede_devolver(caja):
    from zyra.services import auth_service

    venta = _vender(caja)
    linea = returns_service.sale_for_return(venta.sale_id).lines[0]
    auth_service.create_user("JUANA", "5829", "cajero")
    auth_service.logout()
    auth_service.login("JUANA", "5829")

    with pytest.raises(PermissionDenied):
        returns_service.register_refund(venta.sale_id, {linea.sale_item_id: 1})
