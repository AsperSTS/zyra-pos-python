"""Dinero y cantidades exactos: conversión, tipos de columna, SQL y conversión de bases v1.

La idea central: en el archivo hay **enteros** (centavos, milésimas) y hacia el código son pesos y unidades. Estas pruebas
fijan lo que no debe volver a romperse: la suma exacta, el redondeo comercial, que las trampas de escala de SQL fallen
ruidosamente, y que una base vieja se convierta una sola vez y sin perder nada.
"""

from __future__ import annotations

import sqlite3
from decimal import Decimal

import pytest
from sqlalchemy import Column, Integer, create_engine, func, select
from sqlalchemy.orm import Session, declarative_base

from zyra.core.money import (
    from_cents,
    line_cents,
    line_pesos,
    sum_pesos,
    to_cents,
    to_milli,
)
from zyra.data.sqlmoney import line_amount, ratio, scale
from zyra.data.types import Money, Quantity

# ── conversión ───────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("valor", "centavos"),
    [(12.5, 1250), (0.1, 10), (1.15, 115), (19.99, 1999), (0.0, 0), (1234567.89, 123456789), (Decimal("0.035"), 4),
     (0.145, 15), (2.675, 268), (-3.5, -350), (-0.005, -1)],
)
def test_a_centavos_con_redondeo_comercial(valor, centavos):
    assert to_cents(valor) == centavos


def test_los_flotantes_famosos_ya_no_estorban():
    assert to_cents(1.1 + 2.2) == 330  # 3.3000000000000003 en coma flotante
    assert to_cents(0.1 + 0.2) == 30  # 0.30000000000000004
    assert sum_pesos(*([0.1] * 10)) == 1.0  # sumar 0.1 diez veces con float da 0.9999999999999999


@pytest.mark.parametrize("cantidad", [1, 2.5, 0.333, 1000.001, 0])
def test_ida_y_vuelta_exacta(cantidad):
    assert from_cents(to_cents(cantidad)) == pytest.approx(cantidad, abs=0.005)
    for centavos in (0, 1, 99, 100, 123456789):
        assert to_cents(from_cents(centavos)) == centavos  # entero → peso → entero, sin pérdida


@pytest.mark.parametrize("malo", [float("nan"), float("inf"), float("-inf"), "12.5", None, True, [1]])
def test_lo_que_no_es_un_numero_no_entra(malo):
    with pytest.raises(ValueError):
        to_cents(malo)
    with pytest.raises(ValueError):
        to_milli(malo)


def test_el_importe_de_una_linea_se_redondea_a_centavos_por_linea():
    assert line_cents(1250, 3000) == 3750  # 12.50 × 3 = 37.50
    assert line_cents(10, 2500) == 25  # 0.10 × 2.5 = 0.25
    assert line_cents(999, 333) == 333  # 9.99 × 0.333 = 3.32667 → 3.33
    assert line_cents(35, 1) == 0  # 0.35 × 0.001 = 0.00035 → 0
    assert line_cents(50, 1000) == 50 and line_cents(-50, 1000) == -50  # simétrico en negativos
    assert line_cents(5, 100) == 1  # 0.05 × 0.1 = 0.005 → medio centavo sube


def test_el_total_es_la_suma_de_lineas_ya_redondeadas():
    lineas = [(9.99, 0.333), (9.99, 0.333), (9.99, 0.333)]
    total = sum_pesos(*(line_pesos(p, q) for p, q in lineas))
    assert total == pytest.approx(9.99, abs=0.0001)  # 3 × 3.33
    assert to_cents(total) == sum(line_cents(to_cents(p), to_milli(q)) for p, q in lineas)


# ── tipos de columna ─────────────────────────────────────────────────────────────────────────

_Base = declarative_base()


class _Row(_Base):
    __tablename__ = "fila"
    id = Column(Integer, primary_key=True)
    price = Column(Money)
    cost = Column(Money)
    qty = Column(Quantity)
    sub = Column(Money)


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    _Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s, engine


def test_en_el_archivo_hay_enteros_y_en_el_codigo_pesos(session):
    s, engine = session
    s.add(_Row(price=12.5, cost=7.25, qty=3, sub=37.5))
    s.commit()
    with engine.connect() as c:
        crudo = c.exec_driver_sql("SELECT price, cost, qty, sub, typeof(price), typeof(qty) FROM fila").fetchone()
    assert crudo == (1250, 725, 3000, 3750, "integer", "integer")
    fila = s.execute(select(_Row)).scalar_one()
    assert (fila.price, fila.cost, fila.qty, fila.sub) == (12.5, 7.25, 3.0, 37.5)


def test_suma_comparacion_y_resta_en_sql_son_exactas(session):
    s, _ = session
    s.add_all([_Row(price=0.1, cost=0.05) for _ in range(10)])
    s.commit()
    assert s.execute(select(func.sum(_Row.price))).scalar() == 1.0  # 10 × 0.1: con REAL daba 0.9999999999999999
    assert s.execute(select(func.sum(_Row.price - _Row.cost))).scalar() == 0.5
    assert s.execute(select(func.coalesce(func.sum(_Row.price), 0.0)).where(_Row.price > 5)).scalar() == 0.0
    assert s.execute(select(func.count()).where(_Row.price >= 0.1)).scalar() == 10


def test_precio_por_cantidad_en_sql_coincide_con_python_linea_a_linea(session):
    s, _ = session
    casos = [(12.5, 3), (0.1, 2.5), (0.35, 1), (9.99, 0.333), (1234.56, 7), (0.05, 0.1)]
    s.add_all([_Row(price=p, cost=p, qty=q) for p, q in casos])
    s.commit()
    en_sql = [r[0] for r in s.execute(select(line_amount(_Row.price, _Row.qty)).order_by(_Row.id))]
    assert en_sql == [line_pesos(p, q) for p, q in casos]
    assert s.execute(select(func.sum(line_amount(_Row.cost, _Row.qty)))).scalar() == sum_pesos(
        *(line_pesos(p, q) for p, q in casos)
    )


def test_prorrateo_y_razon_en_sql(session):
    s, _ = session
    s.add_all([_Row(price=30.0, sub=10.0), _Row(price=30.0, sub=20.0)])
    s.commit()
    assert [round(r[0], 4) for r in s.execute(select(ratio(_Row.sub, _Row.price)).order_by(_Row.id))] == [0.3333, 0.6667]
    assert [r[0] for r in s.execute(select(scale(_Row.sub, 0.5)).order_by(_Row.id))] == [5.0, 10.0]
    assert s.execute(select(ratio(_Row.sub, 0))).scalars().all() == [None, None]  # nunca divide entre cero


@pytest.mark.parametrize(
    "expresion",
    [lambda: _Row.price * _Row.qty, lambda: _Row.price * 0.5, lambda: 0.5 * _Row.price, lambda: _Row.price / _Row.cost,
     lambda: _Row.qty * 2, lambda: _Row.price % 3],
)
def test_las_multiplicaciones_de_dinero_en_sql_fallan_en_voz_alta(expresion):
    """Mezclar centavos con milésimas da una cifra equivocada SIN error: por eso se prohíbe al armar la consulta."""
    with pytest.raises(TypeError, match="sqlmoney"):
        expresion()


def test_nada_raro_se_guarda(session):
    s, _ = session
    for malo in (float("nan"), float("inf"), "doce"):
        s.add(_Row(price=malo))
        with pytest.raises(Exception):  # noqa: B017 - SQLAlchemy envuelve el ValueError de la conversión
            s.flush()
        s.rollback()


# ── conversión de una base v1 a v2 ───────────────────────────────────────────────────────────


def _base_v1(tmp_path):
    """Una base 'vieja': las columnas de dinero y cantidad son REAL y la versión del esquema es 0."""
    path = tmp_path / "v1.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE products (id INTEGER PRIMARY KEY, barcode TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            cost_price REAL, sale_price REAL NOT NULL, stock REAL, stock_min REAL, unit TEXT, active INTEGER);
        INSERT INTO products VALUES (1,'A','COMAL',12.35,19.99,7.5,2,'PIEZA',1),
                                    (2,'B','QUESO',0.1,0.145,0.333,0,'GRANEL',1),
                                    (3,'C','SIN COSTO',NULL,5,NULL,NULL,'PIEZA',1);
        """
    )
    con.commit()
    con.close()
    return path


def test_una_base_v1_se_convierte_una_vez_y_sin_perder_nada(tmp_path):
    from zyra.data.migrations import sync_schema
    from zyra.data.money_migration import schema_version

    path = _base_v1(tmp_path)
    engine = create_engine(f"sqlite:///{path}")
    assert schema_version(engine) == 0
    informe = sync_schema(engine, backup=True)

    assert schema_version(engine) == 2
    assert informe.money_converted > 0 and informe.backup_path is not None and informe.backup_path.exists()
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT cost_price, sale_price, stock, stock_min FROM products WHERE id=1").fetchone() == (
            1235, 1999, 7500, 2000)  # 12.35 × 100 es 1235.0000000000002 en float: aquí queda 1235
        assert con.execute("SELECT cost_price, sale_price, stock FROM products WHERE id=2").fetchone() == (10, 15, 333)
        assert con.execute("SELECT cost_price, stock, stock_min FROM products WHERE id=3").fetchone() == (None, None, None)
    with sqlite3.connect(informe.backup_path) as respaldo:  # el original quedó intacto
        assert respaldo.execute("SELECT cost_price, sale_price FROM products WHERE id=1").fetchone() == (12.35, 19.99)

    antes = sqlite3.connect(path).execute("SELECT cost_price, sale_price, stock FROM products ORDER BY id").fetchall()
    otra = sync_schema(engine, backup=False)  # idempotente: ya es v2, no vuelve a multiplicar por 100
    assert otra.money_converted == 0
    assert sqlite3.connect(path).execute("SELECT cost_price, sale_price, stock FROM products ORDER BY id").fetchall() == antes


def test_un_valor_que_no_es_numero_aborta_todo_sin_tocar_nada(tmp_path):
    from zyra.data.money_migration import convert_to_cents, schema_version

    path = _base_v1(tmp_path)
    with sqlite3.connect(path) as con:
        con.execute("INSERT INTO products VALUES (4,'D','ROTO','abc',5,1,1,'PIEZA',1)")
    engine = create_engine(f"sqlite:///{path}")
    with pytest.raises(ValueError, match="no es un número"):
        convert_to_cents(engine)
    assert schema_version(engine) == 0
    with sqlite3.connect(path) as con:  # la transacción se deshizo: ni siquiera la fila válida se convirtió
        assert con.execute("SELECT cost_price, sale_price FROM products WHERE id=1").fetchone() == (12.35, 19.99)


def test_una_base_nueva_nace_en_v2_y_no_se_vuelve_a_convertir(tmp_path):
    from zyra.data.migrations import sync_schema
    from zyra.data.money_migration import needs_conversion, schema_version

    engine = create_engine(f"sqlite:///{tmp_path / 'nueva.db'}")
    informe = sync_schema(engine)
    assert informe.initial_creation and schema_version(engine) == 2 and not needs_conversion(engine)


def test_las_columnas_convertidas_salen_de_los_modelos():
    """No hay una lista aparte que se pueda desactualizar: todo Money/Quantity de los modelos se convierte."""
    from zyra.data.money_migration import exact_columns

    columnas = {(t, c) for t, c, _ in exact_columns()}
    for esperado in (("products", "sale_price"), ("products", "stock"), ("sales", "total"), ("sale_items", "unit_cost"),
                     ("sale_items", "quantity"), ("loans", "amount"), ("loan_payments", "amount"), ("refunds", "total"),
                     ("cash_movements", "amount"), ("stock_entries", "quantity"), ("expenses", "amount")):
        assert esperado in columnas, esperado


def test_el_carrito_suma_en_centavos_exactos():
    """Diez artículos de 0.10 cobran exactamente 1.00 (con float daba 0.9999999999999999) y el total es la suma de líneas."""
    from zyra.services.sales_service import Cart, CartLine

    carrito = Cart(lines=[CartLine(i, f"{i}", f"A{i}", 0.1, 0.05, quantity=1.0) for i in range(10)])
    assert carrito.total == 1.0
    tres = Cart(lines=[CartLine(1, "x", "X", 9.99, 5.0, quantity=0.333)] * 3)
    assert tres.total == pytest.approx(9.99, abs=1e-9)  # 3 líneas de 3.33
    assert tres.lines[0].subtotal == 3.33
