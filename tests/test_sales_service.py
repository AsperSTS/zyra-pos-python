"""Reglas de venta: carrito, stock, cambio y fiados."""

from __future__ import annotations

import pytest

from zyra.services import catalog_service, loans_service, sales_service
from zyra.services.sales_service import Cart, SaleError


def test_cart_suma_cantidades_del_mismo_producto(catalog):
    product = catalog.find_for_sale("1001")
    cart = Cart()
    cart.add(product)
    cart.add(product)

    assert len(cart.lines) == 1
    assert cart.lines[0].quantity == 2
    assert cart.total == 40.0


def test_checkout_descuenta_stock(catalog):
    product = catalog.find_for_sale("1001")
    cart = Cart()
    cart.add(product, quantity=3)

    sales_service.checkout(cart, "efectivo", 100.0)

    assert catalog.find_for_sale("1001").stock == 7.0


def test_checkout_calcula_cambio(catalog):
    cart = Cart()
    cart.add(catalog.find_for_sale("1001"))

    result = sales_service.checkout(cart, "efectivo", 50.0)

    assert result.total == 20.0
    assert result.change == 30.0


def test_checkout_rechaza_pago_insuficiente(catalog):
    cart = Cart()
    cart.add(catalog.find_for_sale("1001"))

    with pytest.raises(SaleError, match="menor al total"):
        sales_service.checkout(cart, "efectivo", 5.0)


def test_checkout_rechaza_carrito_vacio(as_admin):
    with pytest.raises(SaleError, match="Agrega artículos"):
        sales_service.checkout(Cart(), "efectivo", 0.0)


def test_fiado_requiere_cliente(catalog):
    cart = Cart()
    cart.add(catalog.find_for_sale("1001"))

    with pytest.raises(SaleError, match="nombre del cliente"):
        sales_service.checkout(cart, "fiado", 0.0)


def test_fiado_abre_prestamo(catalog):
    cart = Cart()
    cart.add(catalog.find_for_sale("1001"), quantity=2)

    sales_service.checkout(cart, "fiado", 0.0, customer_name="Doña Mary")

    pending = loans_service.list_pending()
    assert len(pending) == 1
    assert pending[0].customer_name == "Doña Mary"
    assert pending[0].amount == 40.0


def test_utilidad_usa_costo_congelado(catalog):
    """Cambiar el costo después no debe alterar la utilidad ya registrada."""
    cart = Cart()
    cart.add(catalog.find_for_sale("1001"))
    sales_service.checkout(cart, "efectivo", 20.0)

    utilidad_original = sales_service.today_summary()["profit"]
    assert utilidad_original == pytest.approx(8.0)  # 20 - 12

    product = catalog.find_for_sale("1001")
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
