"""Fiados: abonos parciales, liquidación e historial."""

from __future__ import annotations

import pytest

from zyra.services import loans_service
from zyra.services.loans_service import LoanError


@pytest.fixture()
def caja_creditos(as_admin):
    from zyra.services import cash_service

    cash_service.open_session()
    return as_admin


def test_crear_fiado(as_admin):
    loan_id = loans_service.create_loan("Carlos", 500.0, "5512345678", "Peluche")

    pending = loans_service.list_pending()
    assert len(pending) == 1
    assert pending[0].id == loan_id
    assert pending[0].pending == 500.0
    assert loans_service.total_pending() == 500.0


def test_fiado_requiere_nombre_y_monto(as_admin):
    with pytest.raises(LoanError, match="nombre"):
        loans_service.create_loan("", 100.0)
    with pytest.raises(LoanError, match="mayor a cero"):
        loans_service.create_loan("Ana", 0.0)


def test_abono_parcial_deja_saldo(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 200.0)

    loans_service.register_payment(loan_id, 50.0)

    pending = loans_service.list_pending()
    assert pending[0].amount_paid == 50.0
    assert pending[0].pending == 150.0
    assert not pending[0].is_paid


def test_abono_completo_liquida(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 200.0)

    loans_service.register_payment(loan_id, 200.0)

    assert loans_service.list_pending() == []
    paid = loans_service.list_paid()
    assert len(paid) == 1
    assert paid[0].is_paid
    assert paid[0].date_paid is not None


def test_abono_no_puede_exceder_el_saldo(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 200.0)
    loans_service.register_payment(loan_id, 150.0)

    with pytest.raises(LoanError, match="excede"):
        loans_service.register_payment(loan_id, 100.0)


def test_historial_de_abonos(caja_creditos):
    """El monolito sólo acumulaba el total; aquí cada abono queda registrado."""
    loan_id = loans_service.create_loan("Ana", 300.0)
    loans_service.register_payment(loan_id, 100.0)
    loans_service.register_payment(loan_id, 50.0)

    history = loans_service.payment_history(loan_id)
    assert len(history) == 2
    assert sorted(pago.amount for pago in history) == [50.0, 100.0]
    assert all(pago.user_name == "ADMIN" for pago in history)


def test_marcar_pagado_registra_el_resto(caja_creditos):
    loan_id = loans_service.create_loan("Ana", 300.0)
    loans_service.register_payment(loan_id, 100.0)

    loans_service.mark_paid(loan_id)

    assert loans_service.total_pending() == 0.0
    history = loans_service.payment_history(loan_id)
    assert sum(pago.amount for pago in history) == pytest.approx(300.0)


# ── Créditos a plazo fijo ────────────────────────────────────────────────
# Un teléfono a quincenas. Es lo mismo que un fiado pero con calendario.

import datetime as _dt  # noqa: E402

from zyra.data.models.loans import (  # noqa: E402
    FREQ_BIWEEKLY,
    FREQ_MONTHLY,
    FREQ_WEEKLY,
)


def test_credito_a_plazos_genera_el_calendario(as_admin):
    credito = loans_service.create_credit(
        "DON JOSÉ", total_amount=4000.0, installment_count=8,
        frequency=FREQ_BIWEEKLY, item_description="TELÉFONO SAMSUNG",
    )

    calendario = loans_service.schedule(credito)
    assert len(calendario) == 8
    assert all(pago.amount == 500.0 for pago in calendario)
    assert [pago.number for pago in calendario] == list(range(1, 9))


def test_el_enganche_se_descuenta_del_credito(caja_creditos):
    """`amount` es lo que queda a crédito, no el precio del artículo."""
    credito = loans_service.create_credit(
        "DON JOSÉ", total_amount=4000.0, installment_count=4, down_payment=800.0
    )

    prestamo = loans_service.get_loan(credito)
    assert prestamo.amount == 3200.0
    assert prestamo.down_payment == 800.0
    assert all(pago.amount == 800.0 for pago in prestamo.installments)


def test_el_residuo_del_redondeo_va_al_ultimo_pago(as_admin):
    """1000 entre 3 son 333.33; sin ajuste faltaría un centavo para siempre."""
    credito = loans_service.create_credit("ANA", total_amount=1000.0, installment_count=3)

    calendario = loans_service.schedule(credito)
    assert [pago.amount for pago in calendario] == [333.33, 333.33, 333.34]
    assert sum(pago.amount for pago in calendario) == pytest.approx(1000.0)


@pytest.mark.parametrize(
    "frecuencia,dias",
    [(FREQ_WEEKLY, 7), (FREQ_BIWEEKLY, 15)],
)
def test_las_fechas_respetan_la_frecuencia(as_admin, frecuencia, dias):
    hoy = _dt.date.today()
    credito = loans_service.create_credit(
        "ANA", total_amount=300.0, installment_count=3,
        frequency=frecuencia, first_due_date=hoy,
    )

    calendario = loans_service.schedule(credito)
    assert calendario[0].due_date.date() == hoy
    assert calendario[1].due_date.date() == hoy + _dt.timedelta(days=dias)


def test_el_plazo_mensual_usa_calendario_real(as_admin):
    """31 de enero + 1 mes es el 28 de febrero, no el 3 de marzo."""
    credito = loans_service.create_credit(
        "ANA", total_amount=300.0, installment_count=3,
        frequency=FREQ_MONTHLY, first_due_date=_dt.date(2026, 1, 31),
    )

    fechas = [p.due_date.date() for p in loans_service.schedule(credito)]
    assert fechas == [
        _dt.date(2026, 1, 31),
        _dt.date(2026, 2, 28),
        _dt.date(2026, 3, 31),
    ]


def test_el_abono_se_aplica_al_pago_mas_viejo_primero(caja_creditos):
    """Si debes dos quincenas y pagas una y media, quedas debiendo media."""
    credito = loans_service.create_credit("ANA", total_amount=400.0, installment_count=4)

    loans_service.register_payment(credito, 150.0)  # 1 pago completo + medio

    calendario = loans_service.schedule(credito)
    assert calendario[0].is_paid
    assert calendario[1].paid_amount == 50.0
    assert calendario[1].pending == 50.0
    assert calendario[2].paid_amount == 0.0


def test_el_vencimiento_avanza_al_liquidar_un_pago(caja_creditos):
    hoy = _dt.date.today()
    credito = loans_service.create_credit(
        "ANA", total_amount=400.0, installment_count=4, first_due_date=hoy
    )

    loans_service.register_payment(credito, 100.0)

    prestamo = loans_service.get_loan(credito)
    assert prestamo.next_due_date.date() > hoy


def test_un_credito_vencido_aparece_en_la_lista(as_admin):
    loans_service.create_credit(
        "MOROSO", total_amount=400.0, installment_count=4,
        first_due_date=_dt.date.today() - _dt.timedelta(days=20),
    )
    loans_service.create_credit(
        "AL CORRIENTE", total_amount=400.0, installment_count=4,
        first_due_date=_dt.date.today() + _dt.timedelta(days=10),
    )

    vencidos = loans_service.list_overdue()

    assert len(vencidos) == 1
    assert vencidos[0].customer_name == "MOROSO"
    assert vencidos[0].days_overdue == 20


def test_lo_que_vence_pronto_se_puede_consultar(as_admin):
    loans_service.create_credit(
        "PROXIMO", total_amount=400.0, installment_count=4,
        first_due_date=_dt.date.today() + _dt.timedelta(days=3),
    )
    loans_service.create_credit(
        "LEJANO", total_amount=400.0, installment_count=4,
        first_due_date=_dt.date.today() + _dt.timedelta(days=40),
    )

    proximos = loans_service.list_due_soon(days=7)

    assert [p.customer_name for p in proximos] == ["PROXIMO"]


def test_liquidar_marca_todo_el_calendario_como_pagado(caja_creditos):
    credito = loans_service.create_credit("ANA", total_amount=400.0, installment_count=4)

    loans_service.mark_paid(credito)

    calendario = loans_service.schedule(credito)
    assert all(pago.is_paid for pago in calendario)
    assert loans_service.get_loan(credito).next_due_date is None


def test_el_progreso_se_lee_como_lo_cuenta_el_cliente(caja_creditos):
    credito = loans_service.create_credit("ANA", total_amount=400.0, installment_count=4)
    loans_service.register_payment(credito, 200.0)

    assert loans_service.get_loan(credito).progress_label == "Pago 3 de 4"


def test_el_enganche_no_puede_cubrir_el_total(as_admin):
    with pytest.raises(LoanError, match="venta de contado"):
        loans_service.create_credit(
            "ANA", total_amount=400.0, installment_count=4, down_payment=400.0
        )


def test_un_credito_necesita_al_menos_un_pago(as_admin):
    with pytest.raises(LoanError, match="al menos un pago"):
        loans_service.create_credit("ANA", total_amount=400.0, installment_count=0)


def test_el_fiado_flexible_no_tiene_calendario(as_admin):
    """Un fiado se abona contra el saldo, sin fechas."""
    fiado = loans_service.create_loan("DOÑA MARY", 150.0)

    prestamo = loans_service.get_loan(fiado)
    assert not prestamo.is_fixed_term
    assert prestamo.installments == []
    assert prestamo.term_label == "Abona cuando puede"


def test_el_calendario_se_puede_ver_antes_de_aceptar(as_admin):
    """Que el cliente vea "8 pagos de $437.50" antes de firmar."""
    previa = loans_service.preview_schedule(
        total_amount=4000.0, installment_count=8, down_payment=500.0
    )

    assert len(previa) == 8
    assert previa[0].amount == 437.5
    assert loans_service.list_pending() == [], "la previa no debe guardar nada"


def test_el_resumen_separa_vencidos_de_proximos(as_admin):
    loans_service.create_credit(
        "MOROSO", total_amount=400.0, installment_count=4,
        first_due_date=_dt.date.today() - _dt.timedelta(days=10),
    )
    loans_service.create_credit(
        "PROXIMO", total_amount=800.0, installment_count=4,
        first_due_date=_dt.date.today() + _dt.timedelta(days=2),
    )
    loans_service.create_loan("FIADO SUELTO", 100.0)

    resumen = loans_service.summary()

    assert resumen.overdue_count == 1
    assert resumen.overdue_amount == 400.0
    assert resumen.due_soon_count == 1
    assert resumen.active_count == 3
    assert resumen.fixed_term_count == 2
    assert resumen.total_pending == 1300.0
