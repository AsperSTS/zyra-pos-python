"""Catálogo: validaciones, búsqueda y stock bajo."""

from __future__ import annotations

import pytest

from zyra.services import catalog_service
from zyra.services.catalog_service import CatalogError


def test_no_admite_codigo_duplicado(catalog):
    with pytest.raises(CatalogError, match="Ya existe"):
        catalog.create_product(
            {"barcode": "1001", "name": "Otro", "sale_price": 5.0, "cost_price": 1.0}
        )


def test_valida_campos_obligatorios(as_admin):
    with pytest.raises(CatalogError, match="Falta el código"):
        catalog_service.create_product({"name": "X", "sale_price": 5.0})
    with pytest.raises(CatalogError, match="nombre"):
        catalog_service.create_product({"barcode": "9", "sale_price": 5.0})
    with pytest.raises(CatalogError, match="mayor a cero"):
        catalog_service.create_product({"barcode": "9", "name": "X", "sale_price": 0})


def test_no_admite_costo_mayor_que_el_precio(as_admin):
    """Vender por debajo del costo casi siempre es un dedazo al capturar."""
    with pytest.raises(CatalogError, match="perderías dinero"):
        catalog_service.create_product(
            {"barcode": "9", "name": "X", "sale_price": 5.0, "cost_price": 9.0}
        )


def test_busqueda_por_codigo_exacto_y_por_nombre(catalog):
    assert catalog.find_for_sale("1001").name == "REFRESCO"
    assert catalog.find_for_sale("Gall").barcode == "1002"
    assert catalog.find_for_sale("noexiste") is None


def test_busqueda_ignora_acentos(as_admin):
    catalog_service.create_product(
        {"barcode": "2001", "name": "azúcar morena", "sale_price": 30.0, "cost_price": 20.0}
    )
    assert catalog_service.find_for_sale("azucar").name == "AZÚCAR MORENA"
    assert catalog_service.find_for_sale("AZUCAR").barcode == "2001"


def test_autocompletado_ignora_terminos_cortos(catalog):
    assert catalog.search_products("R") == []
    assert len(catalog.search_products("Re")) == 1


def test_stock_bajo(catalog):
    low = catalog.low_stock_products()

    assert [p.barcode for p in low] == ["1002"]  # 2 unidades, mínimo 5


def test_desactivar_saca_del_listado(catalog):
    product = catalog.find_for_sale("1001")

    catalog.deactivate_product(product.id)

    assert [p.barcode for p in catalog.list_products()] == ["1002"]
    assert catalog.find_for_sale("1001") is None


def test_margen_y_valor_de_inventario(catalog):
    rows = catalog.list_products()
    stats = catalog.inventory_stats(rows)

    assert stats["total"] == 2
    assert stats["low_stock"] == 1
    assert stats["stock_value"] == pytest.approx(10 * 12.0 + 2 * 9.0)

    refresco = next(r for r in rows if r.barcode == "1001")
    assert refresco.margin_pct == pytest.approx(40.0)  # (20-12)/20
