"""Catálogo: validaciones, búsqueda y stock bajo."""

from __future__ import annotations

import pytest

from zyra.services import catalog_service
from zyra.services.catalog_service import CatalogError


def test_admite_codigo_repetido_en_otro_producto(catalog):
    """Antes el código era único. Ahora dos productos (por ejemplo de categorías distintas) pueden compartirlo."""
    catalog.create_product({"barcode": "1001", "name": "Otro", "sale_price": 5.0, "cost_price": 1.0})
    assert len(catalog_service.matches_by_code("1001")) == 2


def test_valida_campos_obligatorios(as_admin):
    with pytest.raises(CatalogError, match="Falta el código"):
        catalog_service.create_product({"name": "X", "sale_price": 5.0})
    with pytest.raises(CatalogError, match="nombre"):
        catalog_service.create_product({"barcode": "9", "sale_price": 5.0})
    with pytest.raises(CatalogError, match="mayor a cero"):
        catalog_service.create_product({"barcode": "9", "name": "X", "sale_price": 0})


def test_no_admite_costo_mayor_que_el_precio(as_admin):
    """Vender por debajo del costo casi siempre es un dedazo al capturar."""
    with pytest.raises(CatalogError, match="se vendería con pérdida"):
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


# ── Producto común (sin código de barras) ────────────────────────────────


def test_producto_comun_exige_el_costo(as_admin):
    """Sin costo, la app reportaría toda la venta como ganancia.

    En un negocio informal buena parte del catálogo entra por aquí; si el costo
    se queda en cero, todos los números del negocio salen inflados.
    """
    with pytest.raises(CatalogError, match="Falta el costo"):
        catalog_service.quick_create("COMAL DE BARRO", 180.0, cost_price=0.0)


def test_producto_comun_rechaza_vender_bajo_el_costo(as_admin):
    with pytest.raises(CatalogError, match="se vendería con pérdida"):
        catalog_service.quick_create("COMAL", 100.0, cost_price=150.0)


def test_producto_comun_exige_unidades(as_admin):
    with pytest.raises(CatalogError, match="unidades"):
        catalog_service.quick_create("COMAL", 180.0, cost_price=110.0, stock=0)


def test_producto_comun_calcula_bien_la_utilidad(as_admin):
    producto = catalog_service.quick_create(
        "COMAL DE BARRO", 180.0, cost_price=110.0, stock=4
    )

    assert producto.cost_price == 110.0
    assert producto.margin_pct == pytest.approx(38.9, abs=0.1)
    assert producto.code_type == "interno"
    assert len(producto.internal_code) == 4


def test_la_importacion_puede_omitir_el_costo(as_admin):
    """Eleventa no siempre trae el costo en el origen."""
    producto = catalog_service.quick_create(
        "TRAIDO DE ELEVENTA", 50.0, cost_price=0.0, require_cost=False
    )

    assert producto.sale_price == 50.0


# ── Edición ──────────────────────────────────────────────────────────────


def _datos(producto, **cambios) -> dict:
    datos = {
        "barcode": producto.barcode,
        "name": producto.name,
        "description": producto.description,
        "sale_price": producto.sale_price,
        "cost_price": producto.cost_price,
        "stock": producto.stock,
        "stock_min": producto.stock_min,
        "category_id": producto.category_id,
    }
    datos.update(cambios)
    return datos


def test_editar_no_cambia_la_existencia(catalog):
    """La existencia sólo cambia con entradas, mermas o ajustes (con rastro)."""
    producto = catalog.find_by_code("1001")

    catalog_service.update_product(producto.id, _datos(producto, name="REFRESCO GRANDE", stock=999))

    editado = catalog.find_by_code("1001")
    assert editado.name == "REFRESCO GRANDE"
    assert editado.stock == producto.stock


def test_editar_el_precio_queda_en_el_historial(catalog):
    from zyra.services import stock_service

    producto = catalog.find_by_code("1001")

    catalog_service.update_product(producto.id, _datos(producto, sale_price=25.0, cost_price=14.0))

    editado = catalog.find_by_code("1001")
    assert (editado.sale_price, editado.cost_price) == (25.0, 14.0)
    cambio = stock_service.price_history(producto.id)[0]
    assert (cambio.old_sale_price, cambio.new_sale_price) == (20.0, 25.0)


def test_editar_sin_cambiar_precio_no_ensucia_el_historial(catalog):
    from zyra.services import stock_service

    producto = catalog.find_by_code("1001")

    catalog_service.update_product(producto.id, _datos(producto, description="LATA"))

    assert stock_service.price_history(producto.id) == []


def test_producto_comun_guarda_el_codigo_escaneado(as_admin):
    """Si se escaneó, la próxima vez que se escanee debe encontrarlo."""
    creado = catalog_service.quick_create(
        "SALSA VALENTINA", 22.0, cost_price=14.0, barcode="7501234599990"
    )

    assert creado.barcode == "7501234599990"
    assert creado.internal_code is None
    assert catalog_service.find_by_code("7501234599990").name == "SALSA VALENTINA"


def test_producto_comun_admite_un_codigo_ya_usado_por_otro_producto(catalog):
    """Desde la versión 3 el mismo código puede estar en dos productos (de categorías distintas): la caja pregunta cuál."""
    creado = catalog_service.quick_create("OTRA COSA", 22.0, cost_price=14.0, barcode="1001")
    assert creado.barcode == "1001"
    assert {p.name for p in catalog_service.matches_by_code("1001")} == {"REFRESCO", "OTRA COSA"}
