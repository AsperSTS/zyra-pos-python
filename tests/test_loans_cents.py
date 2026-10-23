"""Paso 3.8: fiados y créditos a plazos en centavos enteros, sin tolerancias.

Lo que protegen:
* Un fiado de 0.10 abonado en 0.1 y 0.2 llega a saldo EXACTAMENTE cero (con flotantes 0.3 - 0.1 = 0.19999999999999998).
* Ya no hay "tolerancias": un centavo que falta sigue siendo deuda, y un abono de más de un centavo no pasa.
* El calendario de un crédito suma EXACTAMENTE lo financiado, aun con residuos, y nunca deja un pago negativo.
"""

from __future__ import annotations

import pytest

from zyra.core.money import diff_pesos, split_pesos, to_cents
from zyra.data.database import session_scope
from zyra.data.models import Loan, LoanInstallment
from zyra.services import loans_service
from zyra.services.loans_service import LoanError


@pytest.fixture()
def caja_creditos(as_admin):
    from zyra.services import cash_service

    cash_service.open_session()
    return as_admin


# ── el cálculo puro ──────────────────────────────────────────────────────────────────────────


def test_diff_pesos_no_deja_residuo_de_flotante():
    assert 0.3 - 0.1 != 0.2  # el problema que se evita
    assert diff_pesos(0.3, 0.1) == 0.2
    assert diff_pesos(100.0, 99.99) == 0.01


@pytest.mark.parametrize("total,count", [(1000, 3), (100, 6), (0.05, 10), (0.01, 60), (437.5 * 8, 8), (99999.99, 7), (1, 1)])
def test_el_reparto_suma_exacto_y_no_es_negativo(total, count):
    partes = split_pesos(total, count)
    assert len(partes) == count
    assert sum(to_cents(p) for p in partes) == to_cents(total)
    assert all(to_cents(p) >= 0 for p in partes)


def test_el_reparto_conocido():
    assert split_pesos(1000, 3) == [333.33, 333.33, 333.34]
    assert split_pesos(3500, 8) == [437.5] * 8
    assert split_pesos(100, 6) == [16.67] * 5 + [16.65]


def test_el_reparto_rechaza_lo_imposible():
    for total, count in [(100, 0), (-1, 3)]:
        with pytest.raises(ValueError):
            split_pesos(total, count)


# ── abonos ───────────────────────────────────────────────────────────────────────────────────


def test_abonos_de_decimos_llegan_a_cero_exacto(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 0.30)
    loans_service.register_payment(loan_id, 0.10)
    row = loans_service.register_payment(loan_id, 0.20)
    assert row.pending == 0.0 and row.is_paid
    with session_scope() as db:
        loan = db.query(Loan).one()
        assert (loan.amount_paid, loan.pending) == (0.30, 0.0)


def test_un_centavo_que_falta_sigue_siendo_deuda(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 100.0)
    row = loans_service.register_payment(loan_id, 99.99)
    assert row.pending == 0.01 and not row.is_paid  # antes, la tolerancia de 0.01 lo daba por pagado y perdía el centavo
    assert loans_service.total_pending() == 0.01
    assert loans_service.register_payment(loan_id, 0.01).is_paid


def test_no_se_abona_de_mas_ni_un_centavo(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 50.0)
    with pytest.raises(LoanError, match="excede"):
        loans_service.register_payment(loan_id, 50.01)
    assert loans_service.get_loan(loan_id).amount_paid == 0.0


def test_un_abono_menor_a_un_centavo_no_cuenta(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 50.0)
    for malo in (0.0, 0.004, -1.0, float("nan"), float("inf")):
        with pytest.raises(LoanError):
            loans_service.register_payment(loan_id, malo)


def test_un_abono_con_centavos_de_mas_se_redondea_a_centavos(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 50.0)
    row = loans_service.register_payment(loan_id, 10.006)
    assert row.amount_paid == 10.01
    assert loans_service.payment_history(loan_id)[0].amount == 10.01


def test_mil_abonos_de_un_centavo_suman_exacto(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 10.0)
    for _ in range(1000):
        loans_service.register_payment(loan_id, 0.01)
    row = loans_service.get_loan(loan_id)
    assert row.is_paid and row.pending == 0.0 and row.amount_paid == 10.0


def test_liquidar_deja_saldo_exacto(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 0.30)
    loans_service.register_payment(loan_id, 0.10)
    loans_service.mark_paid(loan_id)
    assert loans_service.payment_history(loan_id)[0].amount == 0.20  # el residuo, sin 0.19999999999999998


# ── plazos ───────────────────────────────────────────────────────────────────────────────────


def test_el_calendario_suma_lo_financiado(caja_creditos):
    loan_id = loans_service.create_credit("Luis", 1000.0, 3)
    pagos = loans_service.schedule(loan_id)
    assert [p.amount for p in pagos] == [333.33, 333.33, 333.34]
    assert sum(to_cents(p.amount) for p in pagos) == 100000


def test_el_enganche_se_descuenta_en_centavos(caja_creditos):
    loan_id = loans_service.create_credit("Luis", 100.30, 2, down_payment=0.10)
    assert loans_service.get_loan(loan_id).amount == 100.20
    assert [p.amount for p in loans_service.schedule(loan_id)] == [50.1, 50.1]


def test_un_enganche_igual_al_total_se_rechaza(caja_creditos):
    with pytest.raises(LoanError, match="enganche"):
        loans_service.create_credit("Luis", 100.0, 2, down_payment=100.0)


def test_el_calendario_previo_coincide_con_el_guardado(caja_creditos):
    previo = loans_service.preview_schedule(1000.0, 3, down_payment=0.0)
    loan_id = loans_service.create_credit("Luis", 1000.0, 3)
    assert [p.amount for p in previo] == [p.amount for p in loans_service.schedule(loan_id)]


def test_los_abonos_recorren_el_calendario_sin_residuos(caja_creditos):
    loan_id = loans_service.create_credit("Luis", 1000.0, 3)
    loans_service.register_payment(loan_id, 333.33)
    loans_service.register_payment(loan_id, 333.33)
    pagos = loans_service.schedule(loan_id)
    assert [p.status for p in pagos] == ["pagada", "pagada", "pendiente"]  # sin tolerancia ni residuo
    row = loans_service.register_payment(loan_id, 333.34)
    assert row.is_paid and all(p.is_paid for p in row.installments)


def test_un_pago_a_medias_queda_parcial_y_el_resto_exacto(caja_creditos):
    loan_id = loans_service.create_credit("Luis", 1000.0, 3)
    loans_service.register_payment(loan_id, 400.0)
    pagos = loans_service.schedule(loan_id)
    assert [(p.status, p.paid_amount) for p in pagos] == [("pagada", 333.33), ("parcial", 66.67), ("pendiente", 0.0)]
    assert pagos[1].pending == 266.66


def test_el_resumen_suma_en_centavos(caja_creditos):
    for _ in range(3):
        loans_service.create_loan("Ana", 0.10)
    assert loans_service.summary().total_pending == 0.30
    assert loans_service.total_pending() == 0.30


# ── devolución de un fiado ───────────────────────────────────────────────────────────────────


def test_devolver_parte_de_un_fiado_baja_la_deuda_exacta(caja):
    from zyra.services import catalog_service, returns_service, sales_service

    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale("1001"), 3.0)  # 60
    venta = sales_service.checkout(cart, "fiado", 0.0, "DOÑA MARY")
    loan_id = loans_service.list_pending()[0].id
    renglon = returns_service.sale_for_return(venta.sale_id).lines[0]
    returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 1})
    assert loans_service.get_loan(loan_id).pending == 40.0
    returns_service.register_refund(venta.sale_id, {renglon.sale_item_id: 2})
    row = loans_service.get_loan(loan_id)
    assert row.pending == 0.0 and row.is_paid


# ── bases anteriores ─────────────────────────────────────────────────────────────────────────


def test_el_modelo_no_pierde_centavos_al_leer(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 1234.56)
    with session_scope() as db:
        assert db.get(Loan, loan_id).amount == 1234.56


# ── casos que el código con flotantes y tolerancias resolvía mal ─────────────────────────────


@pytest.mark.parametrize("deuda,abono", [(1.13, 1.12), (2.01, 2.00), (1.38, 1.37)])
def test_un_centavo_de_deuda_nunca_se_da_por_pagado(caja_creditos, deuda, abono):
    """Con `abs(amount - amount_paid) < 0.01`, estos pares dejaban el crédito 'pagado' debiendo un centavo."""
    assert abs(deuda - abono) < 0.01  # el flotante lo confunde con cero
    loan_id = loans_service.create_loan("Ana", deuda)
    row = loans_service.register_payment(loan_id, abono)
    assert not row.is_paid and row.pending == 0.01
    assert loans_service.total_pending() == 0.01


def test_un_pago_del_calendario_corto_por_un_centavo_no_esta_pagado(caja_creditos):
    loan_id = loans_service.create_credit("Luis", 1000.0, 3)
    loans_service.register_payment(loan_id, 333.32)  # al primer pago de 333.33 le falta un centavo
    primero = loans_service.schedule(loan_id)[0]
    assert (primero.status, primero.pending) == ("parcial", 0.01)  # antes, la tolerancia de 0.01 lo daba por pagado


def test_el_saldo_del_modelo_es_exacto():
    from zyra.data.models import Loan

    assert 0.3 - 0.1 != 0.2
    assert Loan(amount=0.30, amount_paid=0.10).pending == 0.2
    assert LoanInstallment(amount=0.30, paid_amount=0.10).pending == 0.2
