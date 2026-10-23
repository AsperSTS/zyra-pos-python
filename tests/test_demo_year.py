"""Datos de demostración: un año de operación inventada.

No se prueba "que se vea bonito", sino que los datos sean **coherentes**: sin
stock negativo, sin devolver más de lo vendido y con los cortes cuadrados
contra sus movimientos. Si el generador miente, las pantallas mienten y las
decisiones de diseño se toman sobre datos imposibles.
"""

from __future__ import annotations

import datetime as _dt

import pytest
from sqlalchemy import func

from zyra.data.database import session_scope
from zyra.data.demo_year import seed_year
from zyra.data.models import (
    CashSession,
    Expense,
    Loan,
    Product,
    Refund,
    RefundItem,
    Sale,
    SaleItem,
    StockEntry,
    User,
)
from zyra.data.models.cash import STATUS_CLOSED

DIAS = 40


@pytest.fixture()
def anio(db):
    seed_year(days=DIAS, seed=7)
    return db


def test_siembra_un_negocio_completo(anio):
    with session_scope() as s:
        assert s.query(Sale).count() > 100
        assert s.query(SaleItem).count() > s.query(Sale).count()
        assert s.query(Refund).count() > 0
        assert s.query(StockEntry).count() > 0
        assert s.query(Loan).count() > 0
        assert s.query(Expense).count() > 0
        assert s.query(User).count() == 4


def test_no_vuelve_a_sembrar_si_ya_hay_ventas(anio):
    assert seed_year(days=5) is False


def test_ningun_producto_queda_en_negativo(anio):
    with session_scope() as s:
        assert s.query(Product).filter(Product.stock < 0).count() == 0


def test_no_se_devuelve_mas_de_lo_vendido(anio):
    with session_scope() as s:
        vendido = dict(
            s.query(SaleItem.id, SaleItem.quantity).all()
        )
        devuelto = dict(
            s.query(RefundItem.sale_item_id, func.sum(RefundItem.quantity))
            .group_by(RefundItem.sale_item_id)
            .all()
        )
    excesos = [item for item, cantidad in devuelto.items() if cantidad > vendido.get(item, 0) + 0.001]
    assert not excesos


def test_las_ventas_caben_en_el_rango_y_en_horario(anio):
    hoy = _dt.date.today()
    with session_scope() as s:
        primera, ultima = s.query(func.min(Sale.date), func.max(Sale.date)).one()
        horas = {d.hour for (d,) in s.query(Sale.date).all()}
    assert primera.date() >= hoy - _dt.timedelta(days=DIAS)
    assert ultima.date() == hoy
    assert min(horas) >= 8 and max(horas) <= 20


def test_los_cortes_cuadran_con_lo_que_pasó_ese_día(anio):
    """Lo esperado del corte = fondo + efectivo del día + entradas − salidas."""
    from zyra.data.models.cash import CASH_IN, CASH_OUT

    with session_scope() as s:
        turnos = s.query(CashSession).filter(CashSession.status == STATUS_CLOSED).all()
        assert len(turnos) >= DIAS - 1
        for turno in turnos[:5]:
            dia = turno.opened_at.date()
            efectivo = (
                s.query(func.coalesce(func.sum(Sale.total), 0.0))
                .filter(func.date(Sale.date) == dia.isoformat(), Sale.payment_method == "efectivo")
                .scalar()
            )
            entradas = sum(m.amount for m in turno.movements if m.move_type == CASH_IN)
            salidas = sum(m.amount for m in turno.movements if m.move_type == CASH_OUT)
            esperado = turno.opening_amount + efectivo + entradas - salidas
            assert turno.expected_amount == pytest.approx(esperado, abs=0.05)
            # El conteo se parece a lo esperado: faltantes chicos, no absurdos.
            assert abs(turno.counted_amount - turno.expected_amount) <= 90


def test_los_creditos_nunca_deben_de_mas(anio):
    with session_scope() as s:
        prestamos = s.query(Loan).all()
    assert prestamos
    for prestamo in prestamos:
        assert 0 <= (prestamo.amount_paid or 0) <= prestamo.amount + 0.01
        assert prestamo.is_paid == ((prestamo.amount_paid or 0) >= prestamo.amount - 0.01)


def test_la_misma_semilla_da_los_mismos_numeros(db, tmp_path, monkeypatch):
    """Determinista: una captura de ayer se puede comparar con la de hoy."""
    from zyra.data.database import reset_db

    seed_year(days=10, seed=99)
    with session_scope() as s:
        primero = s.query(func.count(Sale.id), func.sum(Sale.total)).one()

    otra = tmp_path / "otra"
    otra.mkdir()
    monkeypatch.setenv("ZYRA_DATA_DIR", str(otra))
    reset_db(f"sqlite:///{otra / 'zyra.db'}")
    seed_year(days=10, seed=99)
    with session_scope() as s:
        segundo = s.query(func.count(Sale.id), func.sum(Sale.total)).one()

    assert primero == segundo
