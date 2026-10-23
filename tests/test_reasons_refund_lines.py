"""Paso 3.7: motivos de lista en inventario y devoluciones, una sola convención de signo, devolución con sus líneas.

Lo que protegen:
* Todo movimiento de inventario tiene un motivo de LISTA que corresponde a su tipo (no texto libre con 20 variantes).
* Compra y devolución suman, merma resta, ajuste lleva el signo de la diferencia: ninguna ruta lo rompe.
* Una devolución guarda su motivo de lista (y la nota aparte) y se puede ver renglón por renglón.
"""

from __future__ import annotations

import pytest

from zyra.data.database import session_scope
from zyra.data.models import StockEntry
from zyra.data.models.returns import REFUND_DAMAGED, REFUND_REASON_LABELS
from zyra.data.models.stock import (
    MOVE_ADJUST,
    MOVE_LOSS,
    MOVE_PURCHASE,
    MOVE_REASONS,
    MOVE_RETURN,
    REASON_LABELS,
)
from zyra.services import catalog_service, returns_service, sales_service, stock_service
from zyra.services.returns_service import ReturnError
from zyra.services.stock_service import StockError


def _pid(codigo="1001"):
    return catalog_service.find_for_sale(codigo).id


def _entradas():
    with session_scope() as db:
        return [(e.move_type, e.reason, e.quantity) for e in db.query(StockEntry).order_by(StockEntry.id)]


def test_todo_motivo_tiene_etiqueta():
    for motivos in MOVE_REASONS.values():
        assert all(m in REASON_LABELS for m in motivos)


def test_el_motivo_por_defecto_es_el_primero_de_su_tipo(caja):
    stock_service.register_entry(_pid(), 5.0)
    stock_service.register_entry(_pid(), 1.0, move_type=MOVE_LOSS)
    stock_service.register_entry(_pid(), 2.0, move_type=MOVE_RETURN)
    stock_service.adjust_stock(_pid(), 3.0)
    assert [(t, r) for t, r, _ in _entradas()] == [
        (MOVE_PURCHASE, "compra"), (MOVE_LOSS, "roto"), (MOVE_RETURN, "cliente"), (MOVE_ADJUST, "conteo")]


def test_se_guarda_el_motivo_elegido_y_la_nota_aparte(caja):
    fila = stock_service.register_entry(_pid(), 2.0, move_type=MOVE_LOSS, reason="caducado", notes="lote de marzo")
    assert (fila.reason, fila.reason_label, fila.notes) == ("caducado", "Caducó", "lote de marzo")
    assert stock_service.entry_history(_pid())[0].reason == "caducado"


def test_un_motivo_de_otro_tipo_o_inventado_se_rechaza(caja):
    for tipo, motivo in [(MOVE_LOSS, "conteo"), (MOVE_PURCHASE, "roto"), (MOVE_ADJUST, "caducado"), (MOVE_LOSS, "CADUCADO"),
                         (MOVE_LOSS, "se me cayó"), (MOVE_RETURN, "venta_cancelada_x")]:
        with pytest.raises(StockError, match="motivo"):
            stock_service.register_entry(_pid(), 1.0, move_type=tipo, reason=motivo)
    assert _entradas() == []  # nada se movió


def test_ajustar_con_un_motivo(caja):
    fila = stock_service.adjust_stock(_pid(), 4.0, reason="error_captura")
    assert fila.reason == "error_captura" and fila.quantity == -6.0  # había 10
    with pytest.raises(StockError):
        stock_service.adjust_stock(_pid(), 1.0, reason="roto")


def test_una_sola_convencion_de_signo(caja):
    stock_service.register_entry(_pid(), 5.0, move_type=MOVE_LOSS)  # se escribe en positivo y resta
    stock_service.register_entry(_pid(), 5.0, move_type=MOVE_PURCHASE)
    stock_service.register_entry(_pid(), 2.0, move_type=MOVE_RETURN)
    signos = {tipo: cantidad for tipo, _, cantidad in _entradas()}
    assert signos == {MOVE_LOSS: -5.0, MOVE_PURCHASE: 5.0, MOVE_RETURN: 2.0}
    for tipo in (MOVE_PURCHASE, MOVE_RETURN):
        with pytest.raises(StockError):
            stock_service.register_entry(_pid(), -1.0, move_type=tipo)  # antes la devolución negativa pasaba
    assert len(_entradas()) == 3


def test_cancelar_una_venta_deja_su_motivo(caja):
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 2.0)
    venta = sales_service.checkout(cart, "efectivo", cart.total)
    sales_service.cancel_sale(venta.sale_id, "error")
    assert [(t, r) for t, r, _ in _entradas()] == [(MOVE_RETURN, "venta_cancelada")]


def test_los_movimientos_creados_sin_motivo_reciben_el_de_su_tipo(caja):
    with session_scope(write=True) as db:
        for tipo, esperado in [(MOVE_PURCHASE, "compra"), (MOVE_ADJUST, "conteo"), (MOVE_LOSS, "roto"), (MOVE_RETURN, "cliente")]:
            e = StockEntry(product_id=_pid(), move_type=tipo, quantity=1.0)
            db.add(e)
            db.flush()
            assert e.reason == esperado


def _vender(cantidad=3.0, codigo="1001"):
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale(codigo), cantidad)
    return sales_service.checkout(cart, "efectivo", cart.total)


def test_una_devolucion_guarda_motivo_de_lista_y_nota(caja):
    venta = _vender()
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    r = returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1}, reason="venía rota la tapa",
                                        reason_code=REFUND_DAMAGED, restock=False)
    assert (r.reason_code, r.reason_label, r.reason) == ("danado", REFUND_REASON_LABELS["danado"], "venía rota la tapa")
    assert returns_service.list_refunds()[0].reason_code == "danado"


def test_el_motivo_por_defecto_de_una_devolucion_es_otro(caja):
    venta = _vender()
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    assert returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1}).reason_code == "otro"


def test_un_motivo_de_devolucion_inventado_se_rechaza(caja):
    venta = _vender()
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    with pytest.raises(ReturnError, match="motivo"):
        returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1}, reason_code="porque sí")
    assert returns_service.list_refunds() == []


def test_una_devolucion_se_ve_renglon_por_renglon(caja):
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 2.0)  # 40
    cart.add(catalog_service.find_for_sale("1002"), 1.0)  # 15
    cart.set_line_discount(1, __import__("zyra.core.discounts", fromlist=["x"]).Discount("amount", 5.0))  # 10
    venta = sales_service.checkout(cart, "efectivo", cart.total)
    lineas = {l.name: l.sale_item_id for l in returns_service.sale_for_return(venta.sale_id).lines}
    r = returns_service.register_refund(venta.sale_id, {lineas["REFRESCO"]: 1, lineas["GALLETAS"]: 1})
    detalle = returns_service.refund_lines(r.id)
    assert [(l.name, l.quantity, l.amount) for l in detalle] == [("REFRESCO", 1.0, 20.0), ("GALLETAS", 1.0, 10.0)]
    assert sum(l.amount for l in detalle) == r.total == 30.0
    assert returns_service.refund_lines(9999) == []


def test_una_base_anterior_recibe_motivos(tmp_path):
    import sqlite3

    from sqlalchemy import create_engine

    from zyra.data.migrations import sync_schema

    path = tmp_path / "previa.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        PRAGMA user_version = 2;
        CREATE TABLE stock_entries (id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL, user_id INTEGER, move_type TEXT,
            quantity INTEGER NOT NULL, unit_cost INTEGER, stock_before INTEGER, stock_after INTEGER, date TEXT, supplier TEXT,
            invoice TEXT, notes TEXT);
        INSERT INTO stock_entries (id, product_id, move_type, quantity) VALUES (1,1,'compra',1000),(2,1,'ajuste',-500),
            (3,1,'merma',-1000),(4,1,'devolucion',1000),(5,1,'rara',1000);
        CREATE TABLE refunds (id INTEGER PRIMARY KEY, date TEXT NOT NULL, sale_id INTEGER NOT NULL, total INTEGER NOT NULL,
            cost INTEGER, method TEXT, reason TEXT, restocked INTEGER, user_id INTEGER, user_name TEXT);
        INSERT INTO refunds (id, date, sale_id, total, reason) VALUES (1,'2025-01-01 10:00:00',1,2000,'venía rota');
        """
    )
    con.commit()
    con.close()
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT id, reason FROM stock_entries ORDER BY id").fetchall() == [
            (1, "compra"), (2, "conteo"), (3, "otro"), (4, "cliente"), (5, "otro")]
        assert db.execute("SELECT reason, reason_code FROM refunds").fetchall() == [("venía rota", "otro")]


def test_el_dialogo_de_inventario_ofrece_solo_los_motivos_del_movimiento(caja, qapp):
    from zyra.ui.dialogs import StockEntryDialog

    d = StockEntryDialog(catalog_service.find_for_sale("1001"))
    d.cmb_move.setCurrentIndex(d.cmb_move.findData(MOVE_LOSS))
    assert [d.cmb_reason.itemData(i) for i in range(d.cmb_reason.count())] == list(MOVE_REASONS[MOVE_LOSS])
    d.cmb_reason.setCurrentIndex(d.cmb_reason.findData("caducado"))
    d.inp_quantity.setText("2")
    d._save()
    assert _entradas()[-1][:2] == (MOVE_LOSS, "caducado")
    d.close()


def test_el_dialogo_de_devolucion_no_regresa_al_inventario_lo_danado(caja, qapp):
    from zyra.ui.dialogs import RefundDialog

    venta = _vender()
    d = RefundDialog(venta.sale_id)
    assert d.chk_restock.isChecked()
    d.cmb_reason.setCurrentIndex(d.cmb_reason.findData(REFUND_DAMAGED))
    assert not d.chk_restock.isChecked()
    d.cmb_reason.setCurrentIndex(d.cmb_reason.findData("arrepentido"))
    assert d.chk_restock.isChecked()
    d.cmb_reason.setCurrentIndex(d.cmb_reason.findData(REFUND_DAMAGED))
    d._select_all()
    d._save()
    assert returns_service.list_refunds()[0].reason_code == "danado"
    assert returns_service.list_refunds()[0].restocked is False
    d.close()
