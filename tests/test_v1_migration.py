"""Paso 3.9: migrar una base de Zyra v1 (dinero `FLOAT`) a v2 por completo.

El esquema v1 de `tests/data/schema_v1.sql` es el REAL del código anterior a la migración (volcado de una base creada
con él). Lo que protegen:
* Los valores quedan en centavos/milésimas EXACTOS y las columnas quedan declaradas INTEGER (no 1235.0 en una columna REAL).
* Todo o nada: un valor inválido o un fallo a medias dejan el archivo exactamente como estaba.
* Ninguna fila, id, llave foránea ni índice se pierde, y la base migrada funciona (se puede vender y leer).
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from zyra.data import money_migration
from zyra.data.migrations import sync_schema
from zyra.data.money_migration import exact_columns, schema_version

SCHEMA_V1 = Path(__file__).parent / "data" / "schema_v1.sql"


def _v1(path: Path) -> Path:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA_V1.read_text(encoding="utf-8"))
    con.executescript(
        """
        INSERT INTO categories (id, name) VALUES (1, 'BEBIDAS');
        INSERT INTO products (id, barcode, name, cost_price, sale_price, stock, stock_min, active)
            VALUES (1, '1001', 'REFRESCO', 12.35, 20.1, 10.5, 3, 1), (2, '1002', 'GALLETAS', 9.0, 15.005, 2.0, 1, 1);
        INSERT INTO customers (id, name, credit_limit) VALUES (1, 'DOÑA MARY', 500.0);
        INSERT INTO sales (id, date, total, payment, change, payment_method, customer_id)
            VALUES (1, '2025-03-01 10:00:00', 61.0, 100.0, 39.0, 'efectivo', NULL),
                   (2, '2025-03-02 11:00:00', 30.01, 0.0, 0.0, 'fiado', 1);
        INSERT INTO sale_items (id, sale_id, product_id, quantity, unit_price, unit_cost, subtotal)
            VALUES (1, 1, 1, 3.0, 20.1, 12.35, 60.3), (2, 1, 2, 1.5, 0.47, NULL, 0.7), (3, 2, 2, 2.0, 15.005, 9.0, 30.01);
        INSERT INTO loans (id, customer_id, customer_name, amount, amount_paid, down_payment, is_paid, sale_id, term_type)
            VALUES (1, 1, 'DOÑA MARY', 30.01, 10.1, 0.0, 0, 2, 'flexible');
        INSERT INTO loan_payments (id, loan_id, amount) VALUES (1, 1, 10.1);
        INSERT INTO refunds (id, date, sale_id, total, cost, method, reason, restocked)
            VALUES (1, '2025-03-03 09:00:00', 1, 20.1, 12.35, 'efectivo', 'rota', 1);
        INSERT INTO refund_items (id, refund_id, sale_item_id, product_id, quantity, unit_price, unit_cost, subtotal)
            VALUES (1, 1, 1, 1, 1.0, 20.1, 12.35, 20.1);
        INSERT INTO stock_entries (id, product_id, move_type, quantity, unit_cost, stock_before, stock_after)
            VALUES (1, 1, 'compra', 5.25, 12.35, 5.25, 10.5);
        """
    )
    con.commit()
    con.close()
    return path


def _migrar(path: Path, backup=True):
    return sync_schema(create_engine(f"sqlite:///{path}"), backup=backup)


def _q(path: Path, sql: str):
    with sqlite3.connect(path) as con:
        return con.execute(sql).fetchall()


def _foto(path: Path):
    """Todo lo que importa de un archivo, para comprobar que NO cambió."""
    with sqlite3.connect(path) as con:
        return (
            con.execute("PRAGMA user_version").fetchone(),
            sorted(con.execute("SELECT name, sql FROM sqlite_master").fetchall()),
            {t: con.execute(f'SELECT * FROM "{t}"').fetchall() for (t,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()},
        )


def test_el_esquema_de_prueba_es_v1(tmp_path):
    base = _v1(tmp_path / "v1.db")
    assert schema_version(create_engine(f"sqlite:///{base}")) == 0
    assert "FLOAT" in _q(base, "SELECT sql FROM sqlite_master WHERE name='sales'")[0][0]


def test_los_valores_quedan_exactos_y_enteros(tmp_path):
    base = _v1(tmp_path / "v1.db")
    _migrar(base)
    assert schema_version(create_engine(f"sqlite:///{base}")) == 3
    assert _q(base, "SELECT cost_price, sale_price, stock FROM products ORDER BY id") == [
        (1235, 2010, 10500), (900, 1501, 2000)]  # 15.005 → 1501 (mitad hacia arriba), 12.35 → 1235 (no 1234)
    assert _q(base, "SELECT total, payment, change FROM sales ORDER BY id") == [(6100, 10000, 3900), (3001, 0, 0)]
    assert _q(base, "SELECT quantity, unit_price, unit_cost, subtotal FROM sale_items ORDER BY id") == [
        (3000, 2010, 1235, 6030), (1500, 47, None, 70), (2000, 1501, 900, 3001)]  # el costo desconocido sigue NULL
    assert _q(base, "SELECT amount, amount_paid FROM loans") == [(3001, 1010)]
    assert _q(base, "SELECT quantity FROM stock_entries") == [(5250,)]


def test_las_columnas_quedan_declaradas_integer_y_sin_tipos_sueltos(tmp_path):
    base = _v1(tmp_path / "v1.db")
    _migrar(base)
    with sqlite3.connect(base) as con:
        for tabla, columna, _ in exact_columns():
            declarado = {r[1]: r[2] for r in con.execute(f'PRAGMA table_info("{tabla}")')}[columna]
            assert declarado == "INTEGER", (tabla, columna, declarado)
            sueltos = con.execute(
                f'SELECT COUNT(*) FROM "{tabla}" WHERE typeof("{columna}") NOT IN (\'integer\', \'null\')').fetchone()[0]
            assert sueltos == 0, (tabla, columna)


def test_no_se_pierde_ninguna_fila_ni_id_ni_llave_foranea(tmp_path):
    base = _v1(tmp_path / "v1.db")
    antes = {t: _q(base, f'SELECT COUNT(*) FROM "{t}"')[0][0] for (t,) in _q(base, "SELECT name FROM sqlite_master WHERE type='table'")}
    ids = _q(base, "SELECT id, sale_id, product_id FROM sale_items ORDER BY id")
    _migrar(base)
    for tabla, n in antes.items():
        assert _q(base, f'SELECT COUNT(*) FROM "{tabla}"')[0][0] == n, tabla
    assert _q(base, "SELECT id, sale_id, product_id FROM sale_items ORDER BY id") == ids
    assert _q(base, "PRAGMA foreign_key_check") == []
    assert _q(base, "PRAGMA integrity_check") == [("ok",)]


def test_los_indices_y_las_llaves_foraneas_sobreviven(tmp_path):
    base = _v1(tmp_path / "v1.db")
    _migrar(base)
    indices = {n for (n,) in _q(base, "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'ix_%'")}
    assert {"ix_sale_items_product_sale", "ix_sales_date_user", "ix_sale_items_sale_id"} <= indices
    assert _q(base, "SELECT name FROM sqlite_master WHERE name LIKE '%__nueva%'") == []  # no quedan tablas temporales
    assert _q(base, "PRAGMA foreign_key_list(sale_items)")  # la llave a sales/products sigue declarada
    import contextlib

    with contextlib.closing(sqlite3.connect(base)) as con:
        con.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO sale_items (sale_id, product_id, quantity, unit_price, subtotal) VALUES (999, 1, 1, 1, 1)")


def test_deja_un_respaldo_intacto_con_los_datos_originales(tmp_path):
    base = _v1(tmp_path / "v1.db")
    original = _foto(base)
    reporte = _migrar(base)
    assert reporte.backup_path is not None and reporte.backup_path.exists()
    assert _foto(reporte.backup_path) == original  # el respaldo es la base v1 tal cual


def test_las_columnas_nuevas_de_los_pasos_3_2_a_3_7_se_rellenan(tmp_path):
    base = _v1(tmp_path / "v1.db")
    _migrar(base)
    assert _q(base, "SELECT folio, status FROM sales ORDER BY id") == [(1, "cerrada"), (2, "cerrada")]
    assert _q(base, "SELECT code, name, list_price, discount_amount FROM sale_items ORDER BY id") == [
        ("1001", "REFRESCO", 2010, 0), ("1002", "GALLETAS", 47, 0), ("1002", "GALLETAS", 1501, 0)]
    assert _q(base, "SELECT reason FROM stock_entries") == [("compra",)]
    assert _q(base, "SELECT reason_code FROM refunds") == [("otro",)]
    assert _q(base, "SELECT discount_amount FROM sales ORDER BY id") == [(0,), (0,)]


def test_es_idempotente(tmp_path):
    base = _v1(tmp_path / "v1.db")
    _migrar(base)
    despues = _foto(base)
    segunda = _migrar(base)
    assert not segunda.changed and segunda.backup_path is None
    assert _foto(base) == despues


# ── todo o nada ──────────────────────────────────────────────────────────────────────────────


def test_un_valor_que_no_es_numero_deja_la_base_intacta(tmp_path):
    base = _v1(tmp_path / "v1.db")
    with sqlite3.connect(base) as con:
        con.execute("UPDATE products SET cost_price = 'doce pesos' WHERE id = 2")
    antes = _foto(base)
    with pytest.raises(ValueError, match="doce pesos"):
        money_migration.convert_to_cents(create_engine(f"sqlite:///{base}"))
    assert _foto(base) == antes  # ni un valor convertido, ni la versión, ni una tabla reconstruida


def test_un_fallo_a_medias_de_la_reconstruccion_deshace_todo(tmp_path, monkeypatch):
    base = _v1(tmp_path / "v1.db")
    antes = _foto(base)
    original = money_migration._rebuild_with_integer_columns
    llamadas = []

    def falla_en_la_tercera(cursor, table, report):
        llamadas.append(table.name)
        if len(llamadas) == 3:
            raise RuntimeError("se fue la luz")
        return original(cursor, table, report)

    monkeypatch.setattr(money_migration, "_rebuild_with_integer_columns", falla_en_la_tercera)
    with pytest.raises(RuntimeError, match="se fue la luz"):
        money_migration.convert_to_cents(create_engine(f"sqlite:///{base}"))
    assert len(llamadas) == 3
    assert _foto(base) == antes  # dos tablas ya estaban reconstruidas y los valores convertidos: todo se deshizo


def test_si_la_verificacion_final_falla_no_se_confirma(tmp_path, monkeypatch):
    base = _v1(tmp_path / "v1.db")
    antes = _foto(base)
    monkeypatch.setattr(money_migration, "_rebuild_with_integer_columns", lambda cursor, table, report: None)  # no reconstruye
    with pytest.raises(ValueError, match="sin convertir a entero"):
        money_migration.convert_to_cents(create_engine(f"sqlite:///{base}"))
    assert _foto(base) == antes


def test_una_fila_huerfana_que_ya_existia_no_bloquea_la_migracion(tmp_path):
    base = _v1(tmp_path / "v1.db")
    with sqlite3.connect(base) as con:
        con.execute("INSERT INTO sale_items (id, sale_id, product_id, quantity, unit_price, subtotal) VALUES (9, 999, 1, 1, 1, 1)")
    _migrar(base)  # no la causó la migración: se conserva, no se borra ni se inventa un padre
    assert _q(base, "SELECT id FROM sale_items WHERE id = 9") == [(9,)]


def test_una_falla_en_las_columnas_nuevas_no_toca_el_dinero(tmp_path, monkeypatch):
    base = _v1(tmp_path / "v1.db")
    from zyra.data import migrations

    def revienta(connection, added):
        raise RuntimeError("fallo al rellenar")

    monkeypatch.setattr(migrations, "_backfill_new_columns", revienta)
    with pytest.raises(RuntimeError):
        _migrar(base)
    assert _q(base, "PRAGMA user_version")[0][0] == 0  # sigue siendo v1: la próxima apertura lo reintenta
    assert _q(base, "SELECT total FROM sales ORDER BY id") == [(61.0,), (30.01,)]  # el dinero sigue en pesos, sin convertir
    monkeypatch.undo()
    _migrar(base)  # reintento sin el fallo: termina bien
    assert _q(base, "SELECT total FROM sales ORDER BY id") == [(6100,), (3001,)]


# ── la base migrada se usa ───────────────────────────────────────────────────────────────────


def test_la_base_migrada_se_lee_y_se_vende(tmp_path, monkeypatch):
    from zyra.config.settings import reload_settings
    from zyra.data.database import reset_db
    from zyra.services import auth_service, catalog_service, loans_service, sales_service

    monkeypatch.setenv("ZYRA_DATA_DIR", str(tmp_path))
    reload_settings()
    base = _v1(tmp_path / "zyra.db")
    manager = reset_db(f"sqlite:///{base}")  # abrir la base la migra
    try:
        assert schema_version(manager.engine) == 3
        auth_service.ensure_default_admin()
        auth_service.login("ADMIN", "1234")
        refresco = catalog_service.find_for_sale("1001")
        assert (refresco.sale_price, refresco.cost_price, refresco.stock) == (20.1, 12.35, 10.5)
        assert loans_service.list_pending()[0].pending == 19.91
        cart = sales_service.Cart()
        cart.add(refresco, 2.0)
        venta = sales_service.checkout(cart, "efectivo", 50.0)
        assert venta.total == 40.2 and venta.change == 9.8
        tipos = _q(base, "SELECT typeof(total), typeof(payment), typeof(change) FROM sales ORDER BY id DESC LIMIT 1")
        assert tipos == [("integer", "integer", "integer")]  # lo nuevo también se guarda entero
        assert _q(base, "SELECT stock FROM products WHERE id = 1") == [(8500,)]
    finally:
        auth_service.logout()
        manager.dispose()


def test_una_base_nueva_no_necesita_conversion(tmp_path):
    ruta = tmp_path / "nueva.db"
    reporte = sync_schema(create_engine(f"sqlite:///{ruta}"))
    assert reporte.initial_creation and schema_version(create_engine(f"sqlite:///{ruta}")) == 3
    with sqlite3.connect(ruta) as con:
        assert {r[1]: r[2] for r in con.execute("PRAGMA table_info(sales)")}["total"] == "INTEGER"


def test_copiar_el_archivo_v1_y_migrar_no_toca_el_original(tmp_path):
    original = _v1(tmp_path / "v1.db")
    copia = tmp_path / "copia.db"
    shutil.copy2(original, copia)
    antes = _foto(original)
    _migrar(copia)
    assert _foto(original) == antes


def test_el_cambio_se_calcula_en_centavos_exactos(caja):
    from zyra.services import catalog_service, sales_service

    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 2.0)  # 40.00
    cart.set_line_discount(0, __import__("zyra.core.discounts", fromlist=["x"]).Discount("amount", 0.2))  # 39.80
    venta = sales_service.checkout(cart, "efectivo", 50.0)
    assert (venta.total, venta.change) == (39.8, 10.2)  # 50 - 39.8 = 10.200000000000003 con flotantes
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1002"), 1.0)  # 15.00
    with pytest.raises(sales_service.SaleError, match="menor"):
        sales_service.checkout(cart, "efectivo", 14.99)


def test_si_la_reconstruccion_dejara_llaves_foraneas_rotas_no_se_confirma(tmp_path, monkeypatch):
    base = _v1(tmp_path / "v1.db")
    original = money_migration._rebuild_with_integer_columns

    def rompe_un_padre(cursor, table, report):
        original(cursor, table, report)
        if table.name == "products":
            cursor.execute("DELETE FROM products WHERE id = 1")  # sale_items quedaría apuntando a la nada

    monkeypatch.setattr(money_migration, "_rebuild_with_integer_columns", rompe_un_padre)
    with pytest.raises(ValueError, match="llave"):
        _migrar(base, backup=False)  # las columnas nuevas ya se agregaron; el dinero y la versión no se tocan
    assert _q(base, "PRAGMA user_version")[0][0] == 0
    assert _q(base, "SELECT total FROM sales ORDER BY id") == [(61.0,), (30.01,)]
    assert _q(base, "SELECT id FROM products ORDER BY id") == [(1,), (2,)]  # el borrado del padre se deshizo
