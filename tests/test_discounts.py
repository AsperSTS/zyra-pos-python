"""Paso 3.4: descuentos (% o $) a un renglón o a toda la cuenta.

Lo que protegen:
* Todo en centavos enteros: la suma de las líneas cobradas es EXACTAMENTE el total, aun repartiendo un descuento entre
  renglones con centavos que no dividen parejo.
* Un descuento nunca regala la venta (100 % o más) ni deja un importe negativo.
* Los ingresos y la utilidad usan lo cobrado; la devolución regresa lo pagado, no el precio de lista.
"""

from __future__ import annotations

import datetime as dt

import pytest

from zyra.core.discounts import AMOUNT, PERCENT, Discount, DiscountError, allocate
from zyra.data.database import session_scope
from zyra.data.models import Sale, SaleItem
from zyra.services import catalog_service, returns_service, sales_service
from zyra.services.financial_summary import period_totals
from zyra.services.sales_service import SaleError

pct = lambda v: Discount(PERCENT, v)  # noqa: E731
mon = lambda v: Discount(AMOUNT, v)  # noqa: E731


def _carrito(*codigos_cantidades):
    cart = sales_service.Cart()
    for codigo, cantidad in codigos_cantidades:
        cart.add(catalog_service.find_for_sale(codigo), cantidad)
    return cart


def _rango():
    ahora = dt.datetime.now()
    return ahora - dt.timedelta(hours=1), ahora + dt.timedelta(hours=1)


# ── el cálculo puro ──────────────────────────────────────────────────────────────────────────


def test_el_descuento_se_valida():
    for malo in [(PERCENT, 0), (PERCENT, -5), (PERCENT, 100), (PERCENT, 150), (AMOUNT, 0), (AMOUNT, float("nan")),
                 (AMOUNT, float("inf")), ("otro", 5)]:
        with pytest.raises(DiscountError):
            Discount(*malo)


def test_porcentaje_con_mitad_hacia_arriba():
    assert pct(10).cents_off(1999) == 200  # 199.9 → 200
    assert pct(12.5).cents_off(1000) == 125
    assert pct(33.333).cents_off(10000) == 3333


def test_un_monto_igual_o_mayor_al_importe_se_rechaza():
    assert mon(5).cents_off(1000) == 500
    for off in (10, 10.01, 99):
        with pytest.raises(DiscountError):
            mon(off).cents_off(1000)


@pytest.mark.parametrize("total,bases", [(100, [333, 333, 334]), (1, [1, 1, 1]), (7, [10, 20, 30]), (999, [1, 1, 5000]),
                                          (0, [5, 5]), (50, [50, 50])])
def test_el_reparto_suma_exactamente_el_descuento(total, bases):
    partes = allocate(total, bases)
    assert sum(partes) == total
    assert all(0 <= p <= b for p, b in zip(partes, bases))


def test_el_reparto_es_estable_y_proporcional():
    assert allocate(100, [200, 100, 100, 600]) == [20, 10, 10, 60]
    assert allocate(1, [1, 1, 1]) == [1, 0, 0]  # el centavo sobrante va al primero, siempre igual


def test_el_reparto_rechaza_lo_imposible():
    for total, bases in [(11, [5, 5]), (-1, [5]), (1, [])]:
        with pytest.raises(DiscountError):
            allocate(total, bases)


# ── el carrito ───────────────────────────────────────────────────────────────────────────────


def test_descuento_a_un_renglon(caja):
    cart = _carrito(("1001", 2.0), ("1002", 1.0))  # 40 + 15
    cart.set_line_discount(0, pct(10))
    assert cart.lines[0].subtotal == 36.0
    assert cart.total == 51.0 and cart.total_discount == 4.0


def test_descuento_a_varios_renglones(caja):
    cart = _carrito(("1001", 2.0), ("1002", 1.0))
    cart.set_line_discount(0, mon(10))
    cart.set_line_discount(1, pct(20))
    assert cart.total == 30.0 + 12.0
    assert cart.total_discount == 13.0


def test_descuento_a_la_cuenta_y_a_renglones_se_combinan(caja):
    cart = _carrito(("1001", 1.0), ("1002", 1.0))  # 20 + 15
    cart.set_line_discount(0, mon(5))  # 15 + 15
    cart.set_discount(pct(10))  # sobre 30
    assert (cart.subtotal, cart.cart_discount, cart.total) == (30.0, 3.0, 27.0)
    assert cart.total_discount == 8.0
    assert sum(cart.net_cents()) == 2700


def test_los_descuentos_se_rechazan_si_regalan_la_venta(caja):
    cart = _carrito(("1001", 1.0))
    with pytest.raises(SaleError):
        cart.set_line_discount(0, mon(20))
    with pytest.raises(SaleError):
        cart.set_discount(mon(25))
    with pytest.raises(SaleError):
        sales_service.Cart().set_discount(pct(10))  # carrito vacío


def test_quitar_un_descuento(caja):
    cart = _carrito(("1001", 1.0))
    cart.set_line_discount(0, pct(50))
    cart.set_discount(pct(10))
    cart.set_line_discount(0, None)
    cart.set_discount(None)
    assert cart.total == 20.0 and cart.total_discount == 0.0


def test_un_descuento_en_pesos_que_ya_no_cabe_se_quita_solo(caja):
    cart = _carrito(("1001", 2.0), ("1002", 1.0))
    cart.set_discount(mon(50))  # cabe en 55
    cart.remove(0)  # la cuenta baja a 15: ya no cabe
    assert cart.total == 15.0 and cart.discount is None


def test_vaciar_el_carrito_quita_el_descuento(caja):
    cart = _carrito(("1001", 1.0))
    cart.set_discount(pct(10))
    cart.clear()
    assert cart.discount is None


def test_el_carrito_sigue_serializando(caja):
    cart = _carrito(("1001", 1.0))
    cart.set_discount(pct(10))
    assert sales_service.Cart.from_dict(cart.to_dict()).total == cart.total


# ── cobrar ───────────────────────────────────────────────────────────────────────────────────


def _filas():
    with session_scope() as db:
        venta = db.query(Sale).one()
        lineas = db.query(SaleItem).order_by(SaleItem.id).all()
        return (venta.total, venta.discount_amount,
                [(l.list_price, l.unit_price, l.discount_amount, l.subtotal) for l in lineas])


def test_cobrar_sin_descuento_deja_precio_de_lista_igual(caja):
    cart = _carrito(("1001", 2.0))
    sales_service.checkout(cart, "efectivo", cart.total)
    assert _filas() == (40.0, 0.0, [(20.0, 20.0, 0.0, 40.0)])


def test_cobrar_con_descuento_guarda_lista_descuento_y_cobrado(caja):
    cart = _carrito(("1001", 2.0), ("1002", 1.0))  # 40 + 15 = 55
    cart.set_line_discount(0, pct(10))  # 36 + 15
    cart.set_discount(mon(5.10))  # sobre 51 → 45.90
    res = sales_service.checkout(cart, "efectivo", 100.0)
    total, descuento, lineas = _filas()
    assert (total, res.total, res.change) == (45.9, 45.9, 54.1)
    assert descuento == 9.1
    assert sum(l[3] for l in lineas) == total  # lo cobrado por línea suma EXACTAMENTE el total
    assert sum(l[2] for l in lineas) == descuento
    assert [l[0] for l in lineas] == [20.0, 15.0]  # el precio de lista no se pierde


def test_repartir_centavos_no_pierde_ninguno(caja):
    cart = _carrito(("1001", 3.0), ("1002", 1.0), ("1001", 0.0 + 1.0))  # 1001 → 4 pzas = 80; 1002 = 15
    cart.set_discount(mon(0.01 * 7))
    sales_service.checkout(cart, "efectivo", cart.total)
    total, descuento, lineas = _filas()
    assert total == 94.93 and descuento == 0.07
    assert round(sum(l[3] for l in lineas), 2) == total


def test_el_total_cero_por_descuento_no_se_puede_cobrar(caja):
    cart = _carrito(("1001", 1.0))
    cart.lines[0].discount = pct(50)
    cart.discount = mon(10)  # forzado por fuera de las reglas
    with pytest.raises(SaleError):
        sales_service.checkout(cart, "efectivo", 0.0)


def test_ingresos_y_utilidad_usan_lo_cobrado(caja):
    cart = _carrito(("1001", 2.0))  # 40, costo 24
    cart.set_line_discount(0, pct(25))  # cobra 30
    sales_service.checkout(cart, "efectivo", cart.total)
    with session_scope() as db:
        t = period_totals(db, *_rango())
        linea = db.query(SaleItem).one()
        assert linea.profit == 6.0
    assert (t["revenue"], t["cost"], t["profit"], t["discounts"]) == (30.0, 24.0, 6.0, 10.0)


def test_un_fiado_con_descuento_debe_lo_cobrado(caja):
    from zyra.data.models import Loan

    cart = _carrito(("1001", 2.0))
    cart.set_discount(pct(10))
    sales_service.checkout(cart, "fiado", 0.0, "DOÑA MARY")
    with session_scope() as db:
        assert db.query(Loan).one().amount == 36.0


# ── devolver ─────────────────────────────────────────────────────────────────────────────────


def test_devolver_regresa_lo_pagado_no_el_precio_de_lista(caja):
    cart = _carrito(("1001", 2.0))
    cart.set_line_discount(0, pct(25))  # paga 30 por 2 → 15 c/u
    venta = sales_service.checkout(cart, "efectivo", cart.total)
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    assert renglon.amount_for(1) == 15.0
    assert returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1}).total == 15.0


def test_devolver_por_partes_suma_exactamente_lo_pagado(caja):
    cart = _carrito(("1001", 3.0))  # 60
    cart.set_discount(mon(0.01))  # paga 59.99 por 3 → 19.99666…
    venta = sales_service.checkout(cart, "efectivo", cart.total)
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    id_ = renglon.sale_item_id
    totales = [returns_service.register_refund(venta.sale_id, {id_: 1}).total for _ in range(3)]
    assert round(sum(totales), 2) == 59.99  # la última devolución absorbe el redondeo
    with session_scope() as db:
        t = period_totals(db, *_rango())
    assert t["revenue"] == 0.0


def test_no_se_devuelve_mas_de_lo_pagado(caja):
    cart = _carrito(("1001", 2.0))
    cart.set_discount(pct(50))
    venta = sales_service.checkout(cart, "efectivo", cart.total)
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 2})
    assert returns_service.sale_for_return(venta.sale_id).refunded_total == 20.0
    assert returns_service.sale_for_return(venta.sale_id).fully_refunded


# ── bases anteriores ─────────────────────────────────────────────────────────────────────────


def test_una_base_anterior_recibe_precio_de_lista_y_cero_descuento(tmp_path):
    import sqlite3

    from sqlalchemy import create_engine

    from zyra.data.migrations import sync_schema

    path = tmp_path / "previa.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        PRAGMA user_version = 2;
        CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total INTEGER NOT NULL, payment INTEGER, change INTEGER,
            payment_method TEXT, notes TEXT, customer_id INTEGER, user_id INTEGER, register INTEGER, external_id TEXT);
        INSERT INTO sales VALUES (1,'2025-01-01 10:00:00',4000,4000,0,'efectivo','',NULL,NULL,1,NULL);
        CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER NOT NULL,
            unit_price INTEGER NOT NULL, unit_cost INTEGER, subtotal INTEGER NOT NULL);
        INSERT INTO sale_items VALUES (1,1,NULL,2000,2000,1200,4000);
        """
    )
    con.commit()
    con.close()
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT list_price, discount_amount, unit_price FROM sale_items").fetchall() == [(2000, 0, 2000)]
        assert db.execute("SELECT discount_amount FROM sales").fetchall() == [(0,)]
