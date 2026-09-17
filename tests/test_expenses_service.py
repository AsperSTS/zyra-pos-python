"""Gastos: permisos, rastro de lo borrado y resumen del mes.

Antes `add_expense` y `delete_expense` no revisaban permisos y borrar un gasto
no dejaba rastro. Un gasto borrado sin rastro es la forma más fácil de cuadrar
un faltante.
"""

from __future__ import annotations

import datetime as _dt

import pytest

from zyra.data.database import session_scope
from zyra.data.models import Expense
from zyra.data.models.audit import AUDIT_EXPENSE_DELETE
from zyra.services import audit_service, auth_service, expenses_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.expenses_service import ExpenseError


def _como_cajero():
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")


def test_registrar_un_gasto(as_admin):
    gasto = expenses_service.add_expense("luz", 350.0, "Servicios")

    filas = expenses_service.list_expenses()
    assert [f.id for f in filas] == [gasto]
    assert filas[0].description == "LUZ"  # el catálogo va en mayúsculas


def test_el_cajero_no_puede_registrar_gastos(as_admin):
    _como_cajero()

    with pytest.raises(PermissionDenied):
        expenses_service.add_expense("RETIRO", 500.0)


def test_el_cajero_no_puede_borrar_gastos(as_admin):
    gasto = expenses_service.add_expense("RENTA", 3500.0, "Renta")
    _como_cajero()

    with pytest.raises(PermissionDenied):
        expenses_service.delete_expense(gasto)


def test_borrar_un_gasto_deja_rastro(as_admin):
    """Lo que se borra no desaparece de la bitácora."""
    gasto = expenses_service.add_expense("COMPRA DE BOLSAS", 120.0, "Compras")

    expenses_service.delete_expense(gasto)

    borrados = [e for e in audit_service.history() if e.action == AUDIT_EXPENSE_DELETE]
    assert len(borrados) == 1
    assert "COMPRA DE BOLSAS" in borrados[0].detail
    assert "120.00" in borrados[0].detail
    assert borrados[0].sensitive


def test_borrar_un_gasto_que_no_existe(as_admin):
    with pytest.raises(ExpenseError, match="ya no existe"):
        expenses_service.delete_expense(9999)


def test_una_categoria_desconocida_cae_en_otro(as_admin):
    expenses_service.add_expense("ALGO", 10.0, "Inventada")

    assert expenses_service.list_expenses()[0].category == "Otro"


def test_el_monto_debe_ser_positivo(as_admin):
    with pytest.raises(ExpenseError, match="mayor a cero"):
        expenses_service.add_expense("ALGO", 0)


def _gasto_con_fecha(fecha: _dt.datetime, monto: float, categoria: str) -> None:
    with session_scope() as db:
        db.add(Expense(description="X", amount=monto, category=categoria, date=fecha))


def test_resumen_del_mes_con_desglose(as_admin):
    _gasto_con_fecha(_dt.datetime(2026, 9, 2), 3500, "Renta")
    _gasto_con_fecha(_dt.datetime(2026, 9, 10), 400, "Servicios")
    _gasto_con_fecha(_dt.datetime(2026, 9, 15), 100, "Servicios")
    _gasto_con_fecha(_dt.datetime(2026, 8, 20), 2000, "Renta")  # mes pasado

    resumen = expenses_service.month_summary(_dt.date(2026, 9, 17))

    assert resumen.total == 4000
    assert resumen.count == 3
    assert resumen.previous_total == 2000
    assert resumen.change_pct == pytest.approx(100.0)
    assert resumen.biggest_category == "Renta"
    assert [c.category for c in resumen.by_category] == ["Renta", "Servicios"]
    assert resumen.by_category[0].share_pct == pytest.approx(87.5)


def test_el_total_del_mes_no_incluye_el_mes_siguiente(as_admin):
    _gasto_con_fecha(_dt.datetime(2026, 9, 30, 23, 59), 100, "Otro")
    _gasto_con_fecha(_dt.datetime(2026, 10, 1, 0, 0), 999, "Otro")

    assert expenses_service.month_total(_dt.date(2026, 9, 1)) == 100


def test_diciembre_no_se_desborda_al_anio_siguiente(as_admin):
    _gasto_con_fecha(_dt.datetime(2026, 12, 31), 100, "Otro")
    _gasto_con_fecha(_dt.datetime(2027, 1, 1), 999, "Otro")

    assert expenses_service.month_total(_dt.date(2026, 12, 5)) == 100


def test_listar_por_mes(as_admin):
    _gasto_con_fecha(_dt.datetime(2026, 9, 2), 100, "Renta")
    _gasto_con_fecha(_dt.datetime(2026, 8, 2), 200, "Renta")

    filas = expenses_service.list_expenses(year=2026, month=9)

    assert [f.amount for f in filas] == [100]
