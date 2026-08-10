"""Entradas de mercancía y las tres estrategias de precio."""

from __future__ import annotations

import pytest

from zyra.data.models.stock import (
    MOVE_LOSS,
    MOVE_PURCHASE,
    PRICE_ALL,
    PRICE_KEEP,
    PRICE_NEW_ONLY,
)
from zyra.services import auth_service, catalog_service, sales_service, stock_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.sales_service import Cart
from zyra.services.stock_service import StockError


def _sell(barcode: str, quantity: float) -> None:
    cart = Cart()
    cart.add(catalog_service.find_by_code(barcode), quantity=quantity)
    sales_service.checkout(cart, "efectivo", 100_000.0)


def test_entrada_suma_stock(catalog):
    product = catalog.find_by_code("1001")

    stock_service.register_entry(product.id, quantity=5, unit_cost=13.0)

    assert catalog.find_by_code("1001").stock == 15.0


def test_entrada_queda_firmada_por_el_usuario(catalog):
    product = catalog.find_by_code("1001")
    stock_service.register_entry(product.id, quantity=5, unit_cost=13.0)

    history = stock_service.entry_history(product.id)
    assert len(history) == 1
    assert history[0].user_name == "ADMIN"
    assert history[0].stock_before == 10.0
    assert history[0].stock_after == 15.0


def test_cajero_no_puede_registrar_entradas(catalog):
    product = catalog.find_by_code("1001")
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    with pytest.raises(PermissionDenied):
        stock_service.register_entry(product.id, quantity=100)


def test_no_se_puede_dejar_stock_negativo(catalog):
    product = catalog.find_by_code("1001")

    with pytest.raises(StockError, match="sólo hay 10"):
        stock_service.register_entry(product.id, quantity=-50, move_type=MOVE_LOSS)


def test_merma_siempre_resta(catalog):
    """Aunque se capture en positivo, una merma baja el stock."""
    product = catalog.find_by_code("1001")

    stock_service.register_entry(product.id, quantity=3, move_type=MOVE_LOSS)

    assert catalog.find_by_code("1001").stock == 7.0


# ── Las tres estrategias de precio ───────────────────────────────────────


def test_precio_mantener_actualiza_el_costo_pero_no_el_precio(catalog):
    product = catalog.find_by_code("1001")

    stock_service.register_entry(
        product.id, quantity=5, unit_cost=16.0, price_strategy=PRICE_KEEP
    )

    updated = catalog.find_by_code("1001")
    assert updated.sale_price == 20.0
    # El costo sí sube: si no, el margen reportado sería mentira.
    assert updated.cost_price == 16.0


def test_precio_a_todo_el_stock_sube_de_inmediato(catalog):
    product = catalog.find_by_code("1001")

    stock_service.register_entry(
        product.id,
        quantity=5,
        unit_cost=16.0,
        price_strategy=PRICE_ALL,
        new_sale_price=26.0,
    )

    updated = catalog.find_by_code("1001")
    assert updated.sale_price == 26.0
    assert not updated.has_pending_price


def test_precio_solo_nuevo_espera_a_que_se_agote_lo_viejo(catalog):
    """El caso que ningún POS chico implementa."""
    product = catalog.find_by_code("1001")  # 10 piezas a $20

    stock_service.register_entry(
        product.id,
        quantity=5,
        unit_cost=16.0,
        price_strategy=PRICE_NEW_ONLY,
        new_sale_price=26.0,
    )

    updated = catalog.find_by_code("1001")
    assert updated.stock == 15.0
    assert updated.sale_price == 20.0, "el stock viejo se sigue vendiendo a $20"
    assert updated.next_sale_price == 26.0
    assert updated.next_price_at_stock == 10.0

    # Vender las 5 nuevas: sigue a precio viejo hasta tocar las 10 originales.
    _sell("1001", 4)
    assert catalog.find_by_code("1001").sale_price == 20.0

    _sell("1001", 1)  # stock llega a 10 → se activa el precio nuevo
    final = catalog.find_by_code("1001")
    assert final.stock == 10.0
    assert final.sale_price == 26.0
    assert not final.has_pending_price


def test_el_cambio_automatico_queda_en_el_historial(catalog):
    product = catalog.find_by_code("1001")
    stock_service.register_entry(
        product.id,
        quantity=2,
        unit_cost=16.0,
        price_strategy=PRICE_NEW_ONLY,
        new_sale_price=26.0,
    )
    _sell("1001", 2)

    history = stock_service.price_history(product.id)
    automatic = [c for c in history if c.automatic]
    assert len(automatic) == 1
    assert automatic[0].new_sale_price == 26.0
    assert automatic[0].user_name == "SISTEMA"


def test_cambio_de_precio_sin_entrada(catalog):
    product = catalog.find_by_code("1001")

    stock_service.change_price(product.id, 25.0, strategy=PRICE_ALL, reason="INFLACIÓN")

    assert catalog.find_by_code("1001").sale_price == 25.0
    assert stock_service.price_history(product.id)[0].change_pct == pytest.approx(25.0)


def test_cancelar_un_precio_programado(catalog):
    product = catalog.find_by_code("1001")
    stock_service.register_entry(
        product.id,
        quantity=5,
        price_strategy=PRICE_NEW_ONLY,
        new_sale_price=26.0,
    )

    stock_service.cancel_pending_price(product.id)

    assert not catalog.find_by_code("1001").has_pending_price
    assert stock_service.pending_price_changes() == []


def test_ajuste_por_conteo_fisico(catalog):
    product = catalog.find_by_code("1001")

    entry = stock_service.adjust_stock(product.id, counted=7.0)

    assert catalog.find_by_code("1001").stock == 7.0
    assert entry.quantity == -3.0


def test_ajuste_que_coincide_no_hace_nada(catalog):
    product = catalog.find_by_code("1001")

    with pytest.raises(StockError, match="coincide"):
        stock_service.adjust_stock(product.id, counted=10.0)


def test_entrada_con_precio_nuevo_exige_el_precio(catalog):
    product = catalog.find_by_code("1001")

    with pytest.raises(StockError, match="precio de venta nuevo"):
        stock_service.register_entry(
            product.id, quantity=5, price_strategy=PRICE_ALL, new_sale_price=None
        )


def test_compra_no_acepta_cantidad_negativa(catalog):
    product = catalog.find_by_code("1001")

    with pytest.raises(StockError, match="negativa"):
        stock_service.register_entry(product.id, quantity=-5, move_type=MOVE_PURCHASE)
