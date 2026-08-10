"""Fiados: abonos parciales, liquidación e historial."""

from __future__ import annotations

import pytest

from zyra.services import loans_service
from zyra.services.loans_service import LoanError


def test_crear_fiado(db):
    loan_id = loans_service.create_loan("Carlos", 500.0, "5512345678", "Peluche")

    pending = loans_service.list_pending()
    assert len(pending) == 1
    assert pending[0].id == loan_id
    assert pending[0].pending == 500.0
    assert loans_service.total_pending() == 500.0


def test_fiado_requiere_nombre_y_monto(db):
    with pytest.raises(LoanError, match="nombre"):
        loans_service.create_loan("", 100.0)
    with pytest.raises(LoanError, match="mayor a cero"):
        loans_service.create_loan("Ana", 0.0)


def test_abono_parcial_deja_saldo(db):
    loan_id = loans_service.create_loan("Ana", 200.0)

    loans_service.register_payment(loan_id, 50.0)

    pending = loans_service.list_pending()
    assert pending[0].amount_paid == 50.0
    assert pending[0].pending == 150.0
    assert not pending[0].is_paid


def test_abono_completo_liquida(db):
    loan_id = loans_service.create_loan("Ana", 200.0)

    loans_service.register_payment(loan_id, 200.0)

    assert loans_service.list_pending() == []
    paid = loans_service.list_paid()
    assert len(paid) == 1
    assert paid[0].is_paid
    assert paid[0].date_paid is not None


def test_abono_no_puede_exceder_el_saldo(db):
    loan_id = loans_service.create_loan("Ana", 200.0)
    loans_service.register_payment(loan_id, 150.0)

    with pytest.raises(LoanError, match="excede"):
        loans_service.register_payment(loan_id, 100.0)


def test_historial_de_abonos(db):
    """El monolito sólo acumulaba el total; aquí cada abono queda registrado."""
    loan_id = loans_service.create_loan("Ana", 300.0)
    loans_service.register_payment(loan_id, 100.0)
    loans_service.register_payment(loan_id, 50.0)

    history = loans_service.payment_history(loan_id)
    assert len(history) == 2
    assert sorted(amount for _date, amount, _notes in history) == [50.0, 100.0]


def test_marcar_pagado_registra_el_resto(db):
    loan_id = loans_service.create_loan("Ana", 300.0)
    loans_service.register_payment(loan_id, 100.0)

    loans_service.mark_paid(loan_id)

    assert loans_service.total_pending() == 0.0
    history = loans_service.payment_history(loan_id)
    assert sum(amount for _d, amount, _n in history) == pytest.approx(300.0)
