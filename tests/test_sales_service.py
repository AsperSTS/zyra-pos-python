"""Reglas de venta: carrito, stock, cambio y fiados."""

from __future__ import annotations

import pytest

from zyra.services import catalog_service, loans_service, sales_service
from zyra.services.sales_service import Cart, SaleError


def test_cart_suma_cantidades_del_mismo_producto(caja):
    product = caja.find_for_sale("1001")
    cart = Cart()
    cart.add(product)
    cart.add(product)

    assert len(cart.lines) == 1
    assert cart.lines[0].quantity == 2
    assert cart.total == 40.0


def test_checkout_descuenta_stock(caja):
    product = caja.find_for_sale("1001")
    cart = Cart()
    cart.add(product, quantity=3)

    sales_service.checkout(cart, "efectivo", 100.0)

    assert caja.find_for_sale("1001").stock == 7.0


def test_checkout_calcula_cambio(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))

    result = sales_service.checkout(cart, "efectivo", 50.0)

    assert result.total == 20.0
    assert result.change == 30.0


def test_checkout_rechaza_pago_insuficiente(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))

    with pytest.raises(SaleError, match="menor al total"):
        sales_service.checkout(cart, "efectivo", 5.0)


def test_checkout_rechaza_carrito_vacio(caja):
    with pytest.raises(SaleError, match="Agregue artículos"):
        sales_service.checkout(Cart(), "efectivo", 0.0)


def test_carrito_no_acepta_cantidad_negativa(caja):
    cart = Cart()
    with pytest.raises(SaleError, match="cantidad"):
        cart.add(caja.find_for_sale("1001"), quantity=-1)
    assert cart.is_empty()


def test_checkout_rechaza_cantidad_alterada_sin_cambiar_stock(caja):
    from zyra.data.database import session_scope
    from zyra.data.models import Sale

    cart = Cart()
    cart.add(caja.find_for_sale("1001"))
    cart.lines[0].quantity = -1
    with pytest.raises(SaleError, match="cantidad"):
        sales_service.checkout(cart, "efectivo", 0.0)
    assert caja.find_for_sale("1001").stock == 10.0
    with session_scope() as db:
        assert db.query(Sale).count() == 0


def test_checkout_rechaza_metodo_no_reconocido(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))
    with pytest.raises(SaleError, match="método"):
        sales_service.checkout(cart, "regalo", 20.0)
    assert caja.find_for_sale("1001").stock == 10.0


def test_fiado_no_registra_dinero_que_no_entro(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))
    with pytest.raises(SaleError, match="fiado"):
        sales_service.checkout(cart, "fiado", 20.0, customer_name="MARÍA")


def test_fallo_al_aplicar_precio_pendiente_revierte_toda_la_venta(caja, monkeypatch):
    from zyra.data.database import session_scope
    from zyra.data.models import Sale
    from zyra.services import stock_service

    cart = Cart()
    cart.add(caja.find_for_sale("1001"))

    def fail(_db=None):
        raise RuntimeError("falló precio pendiente")

    monkeypatch.setattr(stock_service, "apply_pending_price_changes", fail)
    with pytest.raises(RuntimeError, match="precio pendiente"):
        sales_service.checkout(cart, "efectivo", 20.0)

    assert caja.find_for_sale("1001").stock == 10.0
    with session_scope() as db:
        assert db.query(Sale).count() == 0


def test_fiado_requiere_cliente(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))

    with pytest.raises(SaleError, match="nombre del cliente"):
        sales_service.checkout(cart, "fiado", 0.0)


def test_fiado_abre_prestamo(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"), quantity=2)

    sales_service.checkout(cart, "fiado", 0.0, customer_name="Doña Mary")

    pending = loans_service.list_pending()
    assert len(pending) == 1
    assert pending[0].customer_name == "Doña Mary"
    assert pending[0].amount == 40.0


def test_utilidad_usa_costo_congelado(caja):
    """Cambiar el costo después no debe alterar la utilidad ya registrada."""
    cart = Cart()
    cart.add(caja.find_for_sale("1001"))
    sales_service.checkout(cart, "efectivo", 20.0)

    utilidad_original = sales_service.today_summary()["profit"]
    assert utilidad_original == pytest.approx(8.0)  # 20 - 12

    product = caja.find_for_sale("1001")
    catalog_service.update_product(
        product.id,
        {
            "barcode": product.barcode,
            "name": product.name,
            "sale_price": product.sale_price,
            "cost_price": 18.0,
            "stock": product.stock,
            "stock_min": product.stock_min,
            "category_id": None,
            "description": "",
        },
    )

    assert sales_service.today_summary()["profit"] == pytest.approx(utilidad_original)


# ── Montos rápidos de efectivo ───────────────────────────────────────────


@pytest.mark.parametrize(
    "total,esperado",
    [
        (187.0, [187.0, 190.0, 200.0, 500.0]),
        (200.0, [200.0, 500.0, 1000.0]),
        (45.5, [45.5, 50.0, 100.0, 200.0]),
        (18.0, [18.0, 20.0, 50.0, 100.0]),
        (1250.0, [1250.0, 1500.0, 2000.0]),
    ],
)
def test_sugiere_los_billetes_con_que_se_suele_pagar(total, esperado):
    assert sales_service.suggest_cash_amounts(total) == esperado


def test_el_primer_monto_es_siempre_el_exacto():
    assert sales_service.suggest_cash_amounts(333.33)[0] == 333.33


def test_nunca_sugiere_menos_que_el_total():
    for total in (1, 19.99, 99, 101, 499, 999.5, 2345):
        assert all(m >= total for m in sales_service.suggest_cash_amounts(total))


def test_sin_total_no_hay_sugerencias():
    assert sales_service.suggest_cash_amounts(0) == []


# ── Ventas del día (F3) ──────────────────────────────────────────────────


def test_ventas_del_dia_con_renglones_y_cajero(caja):
    cart = Cart()
    cart.add(caja.find_for_sale("1001"), quantity=2)
    cart.add(caja.find_for_sale("1002"))
    sales_service.checkout(cart, "tarjeta", 55.0)

    ventas = sales_service.sales_for_day()

    assert len(ventas) == 1
    venta = ventas[0]
    assert venta.total == 55.0
    assert venta.method == "tarjeta"
    assert venta.user_name == "ADMIN"
    assert venta.item_count == 3
    assert {line.name for line in venta.lines} == {"REFRESCO", "GALLETAS"}


def test_ventas_de_otro_dia_no_aparecen(caja):
    import datetime as _dt

    cart = Cart()
    cart.add(caja.find_for_sale("1001"))
    sales_service.checkout(cart, "efectivo", 20.0)

    assert sales_service.sales_for_day(_dt.date.today() - _dt.timedelta(days=1)) == []
