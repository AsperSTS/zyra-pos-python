"""Fallos de escritura reales: ningún saldo queda confirmado a medias."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest
from sqlalchemy import event, select

from zyra.data.base import Base
from zyra.services import (
    cash_service,
    loans_service,
    returns_service,
    sales_service,
    stock_service,
)


def snapshot(db):
    with db.engine.connect() as connection:
        return {
            table.name: connection.execute(select(table).order_by(*table.primary_key.columns)).all()
            for table in Base.metadata.sorted_tables
        }


@contextmanager
def fail_write(db, target, timing):
    armed = False
    fired = False

    def after_write(_conn, _cursor, statement, _params, _context, _many):
        nonlocal armed, fired
        if target in statement.upper():
            armed = True
            if timing == "write" and not fired:
                fired = True
                raise RuntimeError("fallo simulado")

    def before_commit(_conn):
        nonlocal fired
        if armed and not fired:
            fired = True
            raise RuntimeError("fallo simulado")

    event.listen(db.engine, "after_cursor_execute", after_write)
    if timing == "commit":
        event.listen(db.engine, "commit", before_commit)
    try:
        yield
        assert fired, f"No se ejecutó la escritura esperada: {target}"
    finally:
        event.remove(db.engine, "after_cursor_execute", after_write)
        if timing == "commit":
            event.remove(db.engine, "commit", before_commit)


def sell(caja, method="efectivo"):
    cart = sales_service.Cart()
    cart.add(caja.find_by_code("1001"), 2)
    return sales_service.checkout(cart, method, 40 if method == "efectivo" else 0, "ANA")


@pytest.mark.parametrize("timing", ["write", "commit"])
@pytest.mark.parametrize("operation,target", [
    ("venta", "INSERT INTO SALE_ITEMS"),
    ("fiado", "INSERT INTO LOANS"),
    ("devolucion", "INSERT INTO CASH_MOVEMENTS"),
    ("devolucion_fiado", "UPDATE LOANS"),
    ("enganche", "INSERT INTO CASH_MOVEMENTS"),
    ("abono", "INSERT INTO CASH_MOVEMENTS"),
    ("liquidacion", "INSERT INTO CASH_MOVEMENTS"),
    ("entrada", "INSERT INTO PRICE_CHANGES"),
    ("corte", "UPDATE CASH_SESSIONS"),
])
def test_un_fallo_revierte_todas_las_tablas(caja, db, operation, target, timing):
    if operation in ("devolucion", "devolucion_fiado"):
        sale = sell(caja, "fiado" if operation == "devolucion_fiado" else "efectivo")
        item = returns_service.sale_for_return(sale.sale_id).lines[0]
        def run():
            return returns_service.register_refund(sale.sale_id, {item.sale_item_id: 1})
    elif operation in ("abono", "liquidacion"):
        loan_id = loans_service.create_credit("ANA", 400, 4)
        run = (lambda: loans_service.register_payment(loan_id, 150)) if operation == "abono" else (
            lambda: loans_service.mark_paid(loan_id)
        )
    elif operation == "enganche":
        def run():
            return loans_service.create_credit("NUEVO", 400, 4, down_payment=100)
    elif operation in ("venta", "fiado"):
        def run():
            return sell(caja, "fiado" if operation == "fiado" else "efectivo")
    elif operation == "entrada":
        product = caja.find_by_code("1001")
        def run():
            return stock_service.register_entry(
                product.id, 5, unit_cost=14, price_strategy="todo", new_sale_price=25
            )
    else:
        sell(caja)
        def run():
            return cash_service.close_session(40)
    before = snapshot(db)
    with fail_write(db, target, timing), pytest.raises(RuntimeError, match="fallo simulado"):
        run()
    assert snapshot(db) == before
    # La misma operación se puede reintentar sin documentos fantasma.
    run()


def test_abono_y_liquidacion_entran_una_sola_vez_al_corte(caja):
    loan_id = loans_service.create_credit("ANA", 400, 4, down_payment=100)
    assert cash_service.expected_now() == 100
    loans_service.register_payment(loan_id, 100)
    loans_service.mark_paid(loan_id)
    loans_service.mark_paid(loan_id)
    assert cash_service.expected_now() == 400
    assert sum(payment.amount for payment in loans_service.payment_history(loan_id)) == 300
    cut = cash_service.close_session(400)
    assert cut.difference == 0


def test_cajero_cobra_fiado_sin_permiso_para_retiros_libres(caja):
    from zyra.services import auth_service

    loan_id = loans_service.create_loan("ANA", 100)
    auth_service.create_user("LUIS", "7391")
    auth_service.logout()
    auth_service.login("LUIS", "7391")
    loans_service.register_payment(loan_id, 40)
    assert cash_service.expected_now() == 40
    assert loans_service.get_loan(loan_id).pending == 60


def test_devolucion_de_fiado_abonado_no_descarta_dinero(caja, db):
    sale = sell(caja, "fiado")
    loan_id = loans_service.list_pending()[0].id
    loans_service.register_payment(loan_id, 30)
    line = returns_service.sale_for_return(sale.sale_id).lines[0]
    before = snapshot(db)
    with pytest.raises(returns_service.ReturnError, match="saldo pendiente"):
        returns_service.register_refund(sale.sale_id, {line.sale_item_id: 1})
    assert snapshot(db) == before


@pytest.mark.parametrize("operation", ["abono", "liquidacion", "enganche", "devolucion"])
def test_sin_caja_no_se_confirma_un_cambio_de_efectivo(caja, db, operation):
    loan_id = loans_service.create_loan("ANA", 100)
    sale = sell(caja)
    line = returns_service.sale_for_return(sale.sale_id).lines[0]
    cash_service.close_session(40)
    before = snapshot(db)
    operations = {
        "abono": lambda: loans_service.register_payment(loan_id, 30),
        "liquidacion": lambda: loans_service.mark_paid(loan_id),
        "enganche": lambda: loans_service.create_credit("OTRO", 400, 4, down_payment=100),
        "devolucion": lambda: returns_service.register_refund(sale.sale_id, {line.sale_item_id: 1}),
    }
    with pytest.raises((loans_service.LoanError, returns_service.ReturnError), match="caja abierta"):
        operations[operation]()
    assert snapshot(db) == before


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("operation", ["abono", "entrada", "costo", "precio", "corte", "devolucion"])
def test_no_se_guardan_numeros_no_finitos(caja, db, value, operation):
    sale = sell(caja)
    loan = loans_service.create_loan("ANA", 100)
    product = caja.find_by_code("1001")
    line = returns_service.sale_for_return(sale.sale_id).lines[0]
    before = snapshot(db)
    operations = {
        "abono": lambda: loans_service.register_payment(loan, value),
        "entrada": lambda: stock_service.register_entry(product.id, value),
        "costo": lambda: stock_service.register_entry(product.id, 1, unit_cost=value),
        "precio": lambda: stock_service.register_entry(product.id, 1, price_strategy="todo", new_sale_price=value),
        "corte": lambda: cash_service.close_session(value),
        "devolucion": lambda: returns_service.register_refund(sale.sale_id, {line.sale_item_id: value}),
    }
    with pytest.raises((loans_service.LoanError, stock_service.StockError, cash_service.CashError, returns_service.ReturnError)):
        operations[operation]()
    assert snapshot(db) == before


def parallel_attempts(run, error):
    ready = Barrier(2)

    def attempt(_index):
        ready.wait(timeout=5)
        try:
            run()
            return True
        except error:
            return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        return list(executor.map(attempt, range(2)))


def test_dos_devoluciones_simultaneas_no_devuelven_dos_veces(caja):
    sale = sell(caja)
    line = returns_service.sale_for_return(sale.sale_id).lines[0]
    results = parallel_attempts(
        lambda: returns_service.register_refund(sale.sale_id, {line.sale_item_id: 2}), returns_service.ReturnError
    )
    assert sorted(results) == [False, True]
    assert caja.find_by_code("1001").stock == 10
    assert cash_service.expected_now() == 0
    assert len(returns_service.list_refunds()) == 1


def test_dos_abonos_simultaneos_no_cobran_mas_que_la_deuda(caja):
    loan_id = loans_service.create_loan("ANA", 100)
    results = parallel_attempts(lambda: loans_service.register_payment(loan_id, 70), loans_service.LoanError)
    assert sorted(results) == [False, True]
    assert loans_service.get_loan(loan_id).pending == 30
    assert cash_service.expected_now() == 70
    assert len(loans_service.payment_history(loan_id)) == 1


def test_dos_aperturas_simultaneas_no_crean_dos_turnos(as_admin):
    results = parallel_attempts(lambda: cash_service.open_session(100), cash_service.CashError)
    assert sorted(results) == [False, True]
    assert len(cash_service.session_history()) == 1


def test_el_fiado_no_se_puede_crear_sin_sesion(db):
    from zyra.services.auth_service import PermissionDenied

    before = snapshot(db)
    with pytest.raises(PermissionDenied):
        loans_service.create_loan("ANA", 100)
    assert snapshot(db) == before


def test_el_corte_y_una_venta_simultaneos_tienen_un_orden_coherente(caja, monkeypatch):
    from zyra.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "require_open_register", True)  # con turno exigido, una venta tras el corte se rechaza
    ready = Barrier(2)

    def checkout():
        ready.wait(timeout=5)
        try:
            sell(caja)
            return True
        except cash_service.CashError:
            return False

    def close():
        ready.wait(timeout=5)
        return cash_service.close_session(0)

    with ThreadPoolExecutor(max_workers=2) as executor:
        sale = executor.submit(checkout)
        cut = executor.submit(close)
        sold, closed = sale.result(timeout=10), cut.result(timeout=10)
    assert closed.expected_amount == (40 if sold else 0)
    assert closed.ticket_count == (1 if sold else 0)
    assert not cash_service.is_open()


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_no_se_abre_una_caja_con_fondo_no_finito(as_admin, db, value):
    before = snapshot(db)
    with pytest.raises(cash_service.CashError):
        cash_service.open_session(value)
    assert snapshot(db) == before


def test_el_wal_se_sincroniza_antes_de_confirmar(db):
    with db.engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar() == 2  # FULL
