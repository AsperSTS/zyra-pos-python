"""Códigos de barras repetidos (esquema v3).

Dos productos de categorías distintas pueden llevar el mismo código. Lo que se protege:
* Se puede dar de alta, editar y asignar como código alterno sin que el sistema diga que "ya es de otro".
* Al escanear o teclear un código compartido, la caja muestra los productos y vende el que se elige (o nada si se cancela).
* Una base anterior (con el código único) se migra sin perder filas ni llaves, y después acepta códigos repetidos.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from zyra.data.database import session_scope
from zyra.data.migrations import sync_schema
from zyra.data.models import Category, Product, ProductBarcode, SaleItem
from zyra.data.money_migration import schema_version
from zyra.services import catalog_service, sales_service
from zyra.services.catalog_service import CatalogError


def _categoria(nombre):
    with session_scope(write=True) as db:
        cat = Category(name=nombre)
        db.add(cat)
        db.flush()
        return cat.id


def _producto(nombre, codigo, categoria, precio=10.0):
    return catalog_service.create_product({
        "barcode": codigo, "name": nombre, "sale_price": precio, "cost_price": 5.0, "stock": 4.0, "stock_min": 0.0,
        "category_id": categoria,
    })


# ── el catálogo ──────────────────────────────────────────────────────────────────────────────


def test_dos_productos_de_categorias_distintas_pueden_compartir_codigo(as_admin):
    juguetes, ropa = _categoria("JUGUETES"), _categoria("ROPA")
    _producto("CARRITO", "7500000000001", juguetes)
    _producto("PLAYERA", "7500000000001", ropa)  # no truena
    assert {p.name for p in catalog_service.matches_by_code("7500000000001")} == {"CARRITO", "PLAYERA"}


def test_editar_un_producto_con_el_codigo_de_otro_ya_no_truena(as_admin):
    cat = _categoria("VARIOS")
    _producto("UNO", "111", cat)
    dos = _producto("DOS", "222", cat)
    catalog_service.update_product(dos, {"barcode": "111", "name": "DOS", "sale_price": 10.0, "cost_price": 5.0, "stock": 4.0,
                                         "stock_min": 0.0, "category_id": cat})
    assert len(catalog_service.matches_by_code("111")) == 2


def test_un_codigo_alterno_puede_ser_el_principal_de_otro(as_admin):
    cat = _categoria("VARIOS")
    _producto("UNO", "111", cat)
    dos = _producto("DOS", "222", cat)
    catalog_service.add_barcode(dos, "111", "EMPAQUE AZUL")  # no truena
    assert {p.name for p in catalog_service.matches_by_code("111")} == {"UNO", "DOS"}


def test_un_codigo_alterno_repetido_en_el_mismo_producto_sigue_siendo_error(as_admin):
    cat = _categoria("VARIOS")
    uno = _producto("UNO", "111", cat)
    catalog_service.add_barcode(uno, "333")
    with pytest.raises(CatalogError, match="ya está en la lista"):
        catalog_service.add_barcode(uno, "333")
    with pytest.raises(CatalogError, match="ya es el código principal"):
        catalog_service.add_barcode(uno, "111")


def test_un_codigo_que_no_existe_no_devuelve_nada(as_admin):
    assert catalog_service.matches_by_code("999999") == []
    assert catalog_service.matches_by_code("") == []


def test_los_productos_inactivos_no_aparecen_entre_las_opciones(as_admin):
    cat = _categoria("VARIOS")
    _producto("VIEJO", "444", cat)
    nuevo = _producto("NUEVO", "444", cat)
    catalog_service.deactivate_product(_id_de("VIEJO"))
    assert [p.name for p in catalog_service.matches_by_code("444")] == ["NUEVO"]
    assert catalog_service.find_by_code("444").id == nuevo


def _id_de(nombre):
    with session_scope() as db:
        return db.query(Product).filter(Product.name == nombre).one().id


# ── la caja ──────────────────────────────────────────────────────────────────────────────────


def _pos(qapp):
    from zyra.ui.views.pos import POSView

    vista = POSView()
    tab = vista.sale_tabs[0]
    return vista, tab


def test_al_escanear_un_codigo_repetido_la_caja_pregunta(as_admin, qapp, monkeypatch):
    from zyra.ui.views import pos as modulo

    cat_a, cat_b = _categoria("JUGUETES"), _categoria("ROPA")
    _producto("CARRITO", "555", cat_a)
    playera = _producto("PLAYERA", "555", cat_b)
    preguntas = []

    class Elige:
        def __init__(self, code, products, parent=None):
            preguntas.append([p.name for p in products])
            self.chosen = next(p for p in products if p.id == playera)

        def exec(self):
            return 1

    monkeypatch.setattr(modulo, "ProductPickerDialog", Elige)
    vista, tab = _pos(qapp)
    tab._on_scanned("555")
    assert preguntas == [["CARRITO", "PLAYERA"]]
    assert [line.name for line in tab.cart.lines] == ["PLAYERA"]


def test_si_se_cancela_la_eleccion_no_se_agrega_nada(as_admin, qapp, monkeypatch):
    from zyra.ui.views import pos as modulo

    cat = _categoria("VARIOS")
    _producto("UNO", "666", cat)
    _producto("DOS", "666", cat)

    class Cancela:
        def __init__(self, *a, **k):
            self.chosen = None

        def exec(self):
            return 0

    monkeypatch.setattr(modulo, "ProductPickerDialog", Cancela)
    vista, tab = _pos(qapp)
    tab._on_scanned("666")
    assert tab.cart.is_empty()


def test_un_codigo_con_un_solo_producto_se_agrega_directo(as_admin, qapp, monkeypatch):
    from zyra.ui.views import pos as modulo

    cat = _categoria("VARIOS")
    _producto("UNICO", "777", cat)
    monkeypatch.setattr(modulo, "ProductPickerDialog", lambda *a, **k: pytest.fail("no debía preguntar"))
    vista, tab = _pos(qapp)
    tab._on_scanned("777")
    assert [line.name for line in tab.cart.lines] == ["UNICO"]


def test_teclear_un_codigo_repetido_tambien_pregunta(as_admin, qapp, monkeypatch):
    from zyra.ui.views import pos as modulo

    cat = _categoria("VARIOS")
    _producto("UNO", "888", cat)
    _producto("DOS", "888", cat)
    llamadas = []

    class Primero:
        def __init__(self, code, products, parent=None):
            llamadas.append(code)
            self.chosen = products[0]

        def exec(self):
            return 1

    monkeypatch.setattr(modulo, "ProductPickerDialog", Primero)
    vista, tab = _pos(qapp)
    tab._on_typed("888")
    assert llamadas == ["888"] and len(tab.cart.lines) == 1


def test_el_dialogo_de_eleccion_muestra_categoria_precio_y_existencia(as_admin, qapp):
    from zyra.ui.dialogs import ProductPickerDialog

    cat = _categoria("JUGUETES")
    _producto("CARRITO", "999", cat, precio=45.0)
    _producto("OTRO", "999", _categoria("ROPA"), precio=20.0)
    productos = catalog_service.matches_by_code("999")
    dialogo = ProductPickerDialog("999", productos)
    assert dialogo.list.count() == 2
    texto = dialogo.list.item(0).text()
    assert "Juguetes" in texto or "JUGUETES" in texto.upper()
    assert "$" in texto and "existencia" in texto
    dialogo.list.setCurrentRow(1)
    dialogo._accept_current()
    assert dialogo.chosen is not None and dialogo.chosen.name in {"CARRITO", "OTRO"}
    dialogo.close()


# ── la base anterior ─────────────────────────────────────────────────────────────────────────


def _base_v2(path):
    """Una base v2 tal como la dejaba la versión anterior: el código de barras es único."""
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    con = sqlite3.connect(path)
    con.execute("PRAGMA foreign_keys=OFF")
    con.executescript(
        """
        DROP TABLE product_barcodes;
        DROP TABLE products;
        CREATE TABLE products (id INTEGER PRIMARY KEY, barcode VARCHAR NOT NULL UNIQUE, code_type VARCHAR, internal_code VARCHAR UNIQUE,
            name VARCHAR NOT NULL, search_name VARCHAR, description VARCHAR, cost_price INTEGER, sale_price INTEGER NOT NULL,
            next_sale_price INTEGER, next_cost_price INTEGER, next_price_at_stock INTEGER, stock INTEGER, stock_min INTEGER,
            unit VARCHAR, category_id INTEGER, active BOOLEAN, created_at DATETIME, created_by_id INTEGER, external_id VARCHAR);
        CREATE INDEX ix_products_barcode ON products (barcode);
        CREATE TABLE product_barcodes (id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products (id),
            barcode VARCHAR NOT NULL UNIQUE, label VARCHAR, created_at DATETIME);
        CREATE INDEX ix_product_barcodes_barcode ON product_barcodes (barcode);
        CREATE INDEX ix_product_barcodes_product_id ON product_barcodes (product_id);
        INSERT INTO products (id, barcode, code_type, name, search_name, sale_price, stock, stock_min, unit, active)
            VALUES (1, '1001', 'barras', 'REFRESCO', 'REFRESCO', 2000, 8500, 0, 'PIEZA', 1),
                   (2, '1002', 'barras', 'GALLETAS', 'GALLETAS', 1500, 2000, 0, 'PIEZA', 1);
        INSERT INTO product_barcodes (product_id, barcode, label) VALUES (1, '1001-B', 'EMPAQUE');
        """
    )
    con.execute("PRAGMA user_version = 2")
    con.commit()
    con.close()


def test_una_base_v2_se_migra_y_luego_acepta_codigos_repetidos(tmp_path):
    ruta = tmp_path / "v2.db"
    _base_v2(ruta)
    sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    motor = create_engine(f"sqlite:///{ruta}")
    assert schema_version(motor) == 3
    with sqlite3.connect(ruta) as con:
        assert con.execute("SELECT id, barcode, name, stock FROM products ORDER BY id").fetchall() == [
            (1, "1001", "REFRESCO", 8500), (2, "1002", "GALLETAS", 2000)]
        assert con.execute("SELECT product_id, barcode FROM product_barcodes").fetchall() == [(1, "1001-B")]
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        con.execute("INSERT INTO products (barcode, name, search_name, sale_price, stock, stock_min, unit, active, code_type)"
                    " VALUES ('1001', 'OTRO', 'OTRO', 100, 0, 0, 'PIEZA', 1, 'barras')")  # mismo código: ahora sí
        con.commit()
        assert con.execute("SELECT COUNT(*) FROM products WHERE barcode = '1001'").fetchone()[0] == 2


def test_la_migracion_a_v3_no_deja_restos_de_la_tabla_temporal(tmp_path):
    ruta = tmp_path / "v2.db"
    _base_v2(ruta)
    sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    with sqlite3.connect(ruta) as con:
        assert con.execute("SELECT name FROM sqlite_master WHERE name LIKE '%__nueva%'").fetchall() == []
        indices = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='products'")}
        assert "ix_products_barcode" in indices


def test_una_base_nueva_nace_en_v3_sin_codigo_unico(tmp_path):
    ruta = tmp_path / "nueva.db"
    sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    assert schema_version(create_engine(f"sqlite:///{ruta}")) == 3
    with sqlite3.connect(ruta) as con:
        unicos = {r[1] for r in con.execute("PRAGMA index_list(products)") if r[2] == 1}  # índices únicos de la tabla
        columnas = {con.execute(f"PRAGMA index_info('{nombre}')").fetchone()[2] for nombre in unicos}
        assert columnas == {"internal_code"}  # el código de barras ya no es único; el interno sí


def test_una_migracion_que_falla_no_se_confirma(tmp_path, monkeypatch):
    from zyra.data import migrations

    ruta = tmp_path / "v2.db"
    _base_v2(ruta)

    def falla(cursor, table):
        raise RuntimeError("se fue la luz")

    monkeypatch.setattr(migrations, "_loosen_barcodes", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("se fue la luz")))
    with pytest.raises(RuntimeError):
        sync_schema(create_engine(f"sqlite:///{ruta}"), backup=False)
    with sqlite3.connect(ruta) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == 2  # sigue en v2: el próximo arranque lo reintenta
