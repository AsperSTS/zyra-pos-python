"""Paso 3.2: la línea de venta es un snapshot, el producto es opcional, la venta se cancela (no se borra) y tiene folio.

Lo que protegen:
* El folio es consecutivo y NUNCA se reutiliza (una cancelada conserva el suyo): un hueco significaría que algo se borró.
* Lo que se vendió queda con su nombre y código aunque el producto cambie de nombre o desaparezca.
* Una línea sin producto de catálogo (un producto común, o los datos de Eleventa) se ve y se devuelve sin romper nada.
* Cancelar saca la venta de TODOS los totales, devuelve el existencias y deja rastro.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func

from zyra.data.database import session_scope
from zyra.data.models import Product, Sale, SaleItem
from zyra.data.models.sales import SALE_CANCELLED, SALE_CLOSED
from zyra.services import auth_service, dashboard_service, returns_service, sales_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.sales_service import SaleError


def _vender(catalogo, codigo="1001", cantidad=2.0):
    cart = sales_service.Cart()
    cart.add(catalogo.find_for_sale(codigo), cantidad)
    return sales_service.checkout(cart, "efectivo", cart.total)


def _venta(sale_id):
    with session_scope() as db:
        s = db.query(Sale).execution_options(include_cancelled=True).filter(Sale.id == sale_id).one()
        return s.folio, s.status, s.cancel_reason


# ── folio ────────────────────────────────────────────────────────────────────────────────────


def test_los_folios_son_consecutivos(caja):
    ids = [_vender(caja).sale_id for _ in range(3)]
    assert [_venta(i)[0] for i in ids] == [1, 2, 3]


def test_un_folio_cancelado_nunca_se_reutiliza(caja):
    a, b = _vender(caja), _vender(caja)
    sales_service.cancel_sale(b.sale_id, "se equivocó")
    c = _vender(caja)
    assert [_venta(i)[0] for i in (a.sale_id, b.sale_id, c.sale_id)] == [1, 2, 3]  # la 2 sigue siendo de la cancelada


# ── snapshot ─────────────────────────────────────────────────────────────────────────────────


def test_la_linea_guarda_el_codigo_y_el_nombre_de_ese_momento(caja):
    venta = _vender(caja)
    with session_scope() as db:
        linea = db.query(SaleItem).filter(SaleItem.sale_id == venta.sale_id).one()
        assert (linea.code, linea.name) == ("1001", "REFRESCO")
        assert linea.product_id is not None


def test_el_snapshot_sobrevive_a_renombrar_el_producto(caja):
    venta = _vender(caja)
    producto = caja.find_for_sale("1001")
    caja.update_product(producto.id, {"barcode": "1001", "name": "REFRESCO DE COLA", "sale_price": 25.0,
                                      "cost_price": 12.0, "stock": 8.0, "stock_min": 3.0})
    dia = sales_service.sales_for_day()
    assert dia[0].lines[0].name == "REFRESCO"  # como se vendió, no como se llama hoy
    assert dia[0].lines[0].unit_price == 20.0


def test_una_linea_sin_producto_se_muestra_y_se_devuelve(caja):
    venta = _vender(caja)
    with session_scope(write=True) as db:  # como las de Eleventa: producto común o ya inexistente
        linea = db.query(SaleItem).filter(SaleItem.sale_id == venta.sale_id).one()
        linea.product_id = None
    assert sales_service.sales_for_day()[0].lines[0].name == "REFRESCO"
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    assert (renglon.name, renglon.product_id) == ("REFRESCO", None)
    antes = caja.find_for_sale("1001").stock
    devolucion = returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1})
    assert devolucion.total == 20.0
    assert caja.find_for_sale("1001").stock == antes  # sin producto no hay existencias que regresar


# ── cancelar ─────────────────────────────────────────────────────────────────────────────────


def test_cancelar_regresa_el_stock_y_conserva_el_folio(caja):
    antes = caja.find_for_sale("1001").stock
    venta = _vender(caja, cantidad=3.0)
    assert caja.find_for_sale("1001").stock == antes - 3
    sales_service.cancel_sale(venta.sale_id, "cliente se arrepintió")
    assert caja.find_for_sale("1001").stock == antes
    assert _venta(venta.sale_id) == (1, SALE_CANCELLED, "cliente se arrepintió")


def test_la_venta_cancelada_sale_de_todos_los_totales(caja):
    buena, mala = _vender(caja, "1001", 1.0), _vender(caja, "1002", 2.0)  # 20.00 y 30.00
    assert dashboard_service.load().gross_revenue == 50.0
    sales_service.cancel_sale(mala.sale_id, "error de captura")
    assert dashboard_service.load().gross_revenue == 20.0
    assert [s.id for s in sales_service.sales_for_day()] == [buena.sale_id]
    with session_scope() as db:
        assert db.query(func.coalesce(func.sum(Sale.total), 0.0)).scalar() == 20.0  # filtro automático en cualquier consulta
        assert db.query(func.count(SaleItem.id)).join(Sale, SaleItem.sale_id == Sale.id).scalar() == 1
        # y se puede pedir explícitamente verlas
        todas = db.query(func.count(Sale.id)).execution_options(include_cancelled=True).scalar()
        assert todas == 2


def test_no_se_cancela_dos_veces_ni_sin_motivo(caja):
    venta = _vender(caja)
    with pytest.raises(SaleError, match="por qué"):
        sales_service.cancel_sale(venta.sale_id, "   ")
    sales_service.cancel_sale(venta.sale_id, "ok")
    with pytest.raises(SaleError, match="ya estaba cancelada"):
        sales_service.cancel_sale(venta.sale_id, "otra vez")
    with pytest.raises(SaleError, match="ya no existe"):
        sales_service.cancel_sale(9999, "no existe")


def test_no_se_cancela_una_venta_con_devoluciones_ni_un_fiado(caja):
    venta = _vender(caja)
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1})
    with pytest.raises(SaleError, match="devoluciones"):
        sales_service.cancel_sale(venta.sale_id, "ya devolvió")

    cart = sales_service.Cart()
    cart.add(caja.find_for_sale("1002"), 1.0)
    fiado = sales_service.checkout(cart, "fiado", 0.0, "DOÑA MARY")
    with pytest.raises(SaleError, match="Fiados"):
        sales_service.cancel_sale(fiado.sale_id, "quiero cancelarla")
    assert _venta(fiado.sale_id)[1] == SALE_CLOSED


def test_un_cajero_no_puede_cancelar(caja):
    from zyra.data.models.users import ROLE_CASHIER

    venta = _vender(caja)
    auth_service.create_user("JUANA", "5678", ROLE_CASHIER)
    auth_service.logout()
    auth_service.login("JUANA", "5678")
    with pytest.raises(PermissionDenied):
        sales_service.cancel_sale(venta.sale_id, "no debería poder")


def test_cancelar_deja_rastro_en_la_auditoria(caja):
    from zyra.data.models.audit import AUDIT_SALE_VOID
    from zyra.services import audit_service

    venta = _vender(caja)
    sales_service.cancel_sale(venta.sale_id, "se cobró doble")
    assert any(e.action == AUDIT_SALE_VOID for e in audit_service.history(action=AUDIT_SALE_VOID))


# ── bases existentes ─────────────────────────────────────────────────────────────────────────


def test_una_base_anterior_recibe_folio_y_snapshot(tmp_path):
    """Las ventas de antes del paso 3.2 no tienen folio ni snapshot: se reconstruyen sin perder nada."""
    import sqlite3

    from sqlalchemy import create_engine

    from zyra.data.migrations import sync_schema

    path = tmp_path / "previa.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        PRAGMA user_version = 2;
        CREATE TABLE products (id INTEGER PRIMARY KEY, barcode TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            cost_price INTEGER, sale_price INTEGER NOT NULL, stock INTEGER, stock_min INTEGER, unit TEXT, active INTEGER);
        INSERT INTO products VALUES (1,'1001','REFRESCO',1200,2000,10000,3000,'PIEZA',1);
        CREATE TABLE sales (id INTEGER PRIMARY KEY, date TEXT, total INTEGER NOT NULL, payment INTEGER, change INTEGER,
            payment_method TEXT, notes TEXT, customer_id INTEGER, user_id INTEGER, register INTEGER, external_id TEXT);
        INSERT INTO sales VALUES (1,'2025-01-01 10:00:00',2000,2000,0,'efectivo','',NULL,NULL,1,NULL),
                                 (2,'2025-01-02 10:00:00',4000,4000,0,'efectivo','',NULL,NULL,1,NULL);
        CREATE TABLE sale_items (id INTEGER PRIMARY KEY, sale_id INTEGER, product_id INTEGER, quantity INTEGER NOT NULL,
            unit_price INTEGER NOT NULL, unit_cost INTEGER, subtotal INTEGER NOT NULL);
        INSERT INTO sale_items VALUES (1,1,1,1000,2000,1200,2000),(2,2,1,2000,2000,1200,4000);
        """
    )
    con.commit()
    con.close()

    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)

    with sqlite3.connect(path) as db:
        assert db.execute("SELECT id, folio, status FROM sales ORDER BY id").fetchall() == [
            (1, 1, SALE_CLOSED), (2, 2, SALE_CLOSED)]
        assert db.execute("SELECT code, name FROM sale_items ORDER BY id").fetchall() == [
            ("1001", "REFRESCO"), ("1001", "REFRESCO")]
        assert db.execute("SELECT stock FROM products").fetchone()[0] == 10000  # nada se movió


def test_el_corte_de_caja_y_el_resumen_financiero_tambien_excluyen_la_cancelada(caja):
    """Lo que de verdad importa: una venta cancelada NO debe seguir sumando en el efectivo esperado ni en la utilidad."""
    import datetime as dt

    from zyra.services import cash_service
    from zyra.services.financial_summary import period_totals

    buena, mala = _vender(caja, "1001", 1.0), _vender(caja, "1002", 2.0)  # efectivo 20.00 y 30.00
    assert cash_service.expected_now() == 50.0
    sales_service.cancel_sale(mala.sale_id, "error")
    assert cash_service.expected_now() == 20.0
    assert cash_service.current_session().total_sales == 20.0

    ahora = dt.datetime.now()
    with session_scope() as db:
        t = period_totals(db, ahora - dt.timedelta(hours=1), ahora + dt.timedelta(hours=1))
    assert (t["gross_revenue"], t["tickets"], t["cost"], t["profit"]) == (20.0, 1.0, 12.0, 8.0)
