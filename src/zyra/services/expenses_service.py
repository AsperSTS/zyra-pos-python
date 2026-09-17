"""Gastos del negocio.

## Lo que se corrigió aquí

`add_expense` y `delete_expense` **no revisaban permisos**, y borrar un gasto
era definitivo y sin rastro. Eso contradecía la regla del proyecto de que los
permisos viven en los servicios, no en la UI: la pantalla de Gastos se
escondía al cajero, pero cualquier código que llamara al servicio podía
registrar o borrar gastos.

Un gasto borrado sin rastro es la forma más fácil de "cuadrar" un faltante.
Ahora registrar y borrar exigen `registrar_gasto`, y **borrar queda en la
bitácora** con el monto y la descripción de lo que se borró.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import func

from zyra.core.serialization import Serializable
from zyra.core.text import upper
from zyra.data.database import session_scope
from zyra.data.models import Expense
from zyra.data.models.expenses import EXPENSE_CATEGORIES
from zyra.services import auth_service


class ExpenseError(Exception):
    """Error de negocio al registrar un gasto."""


@dataclass(frozen=True)
class ExpenseRow(Serializable):
    id: int
    date: _dt.datetime
    description: str
    category: str
    amount: float


@dataclass(frozen=True)
class CategoryTotal(Serializable):
    category: str
    total: float
    share_pct: float


@dataclass(frozen=True)
class MonthSummary(Serializable):
    """Resumen del mes para la cabecera de la pantalla de gastos."""

    year: int
    month: int
    total: float
    previous_total: float
    count: int
    #: De mayor a menor.
    by_category: list[CategoryTotal] = field(default_factory=list)

    @property
    def change_pct(self) -> float | None:
        if not self.previous_total:
            return None
        return (self.total - self.previous_total) / self.previous_total * 100

    @property
    def biggest_category(self) -> str:
        return self.by_category[0].category if self.by_category else ""


def _month_bounds(year: int, month: int) -> tuple[_dt.datetime, _dt.datetime]:
    start = _dt.datetime(year, month, 1)
    end = _dt.datetime(year + 1, 1, 1) if month == 12 else _dt.datetime(year, month + 1, 1)
    return start, end


def list_expenses(
    limit: int = 200,
    year: int | None = None,
    month: int | None = None,
    category: str | None = None,
) -> list[ExpenseRow]:
    with session_scope() as session:
        query = session.query(Expense)
        if year and month:
            start, end = _month_bounds(year, month)
            query = query.filter(Expense.date >= start, Expense.date < end)
        if category:
            query = query.filter(Expense.category == category)
        rows = query.order_by(Expense.date.desc()).limit(limit).all()
        return [
            ExpenseRow(e.id, e.date, e.description, e.category or "Otro", e.amount)
            for e in rows
        ]


def month_total(when: _dt.date | None = None) -> float:
    """Suma del mes en SQL, no en Python.

    El monolito sumaba sobre los 100 gastos más recientes, así que en un negocio
    con muchos movimientos el 'total del mes' salía incompleto.

    Se filtra por rango de fechas, no con `extract("month")`: el rango usa el
    índice de `date`, `extract` obliga a recorrer la tabla.
    """
    when = when or _dt.date.today()
    start, end = _month_bounds(when.year, when.month)
    with session_scope() as session:
        return float(
            session.query(func.coalesce(func.sum(Expense.amount), 0.0))
            .filter(Expense.date >= start, Expense.date < end)
            .scalar()
            or 0.0
        )


def month_summary(when: _dt.date | None = None) -> MonthSummary:
    """Total del mes, contra el mes pasado, y desglose por categoría."""
    when = when or _dt.date.today()
    start, end = _month_bounds(when.year, when.month)
    previous_day = start.date() - _dt.timedelta(days=1)

    with session_scope() as session:
        rows = (
            session.query(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
            .filter(Expense.date >= start, Expense.date < end)
            .group_by(Expense.category)
            .order_by(func.sum(Expense.amount).desc())
            .all()
        )

    total = sum(float(amount or 0) for _, amount, _ in rows)
    count = sum(int(n or 0) for _, _, n in rows)
    by_category = [
        CategoryTotal(
            category=cat or "Otro",
            total=float(amount or 0),
            share_pct=(float(amount or 0) / total * 100) if total else 0.0,
        )
        for cat, amount, _ in rows
    ]
    return MonthSummary(
        year=when.year,
        month=when.month,
        total=total,
        previous_total=month_total(previous_day),
        count=count,
        by_category=by_category,
    )


def add_expense(description: str, amount: float, category: str = "Otro") -> int:
    session_user = auth_service.require("registrar_gasto")

    description = upper(description)
    if not description:
        raise ExpenseError("Escribe en qué se gastó.")
    if amount <= 0:
        raise ExpenseError("El monto debe ser mayor a cero.")
    if category not in EXPENSE_CATEGORIES:
        category = "Otro"

    with session_scope() as session:
        expense = Expense(description=description, amount=amount, category=category)
        session.add(expense)
        session.flush()
        expense_id = expense.id

    from zyra.data.models.audit import AUDIT_EXPENSE_ADD
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_EXPENSE_ADD,
        f"{description} — {amount:.2f} ({category})",
        target_type="gasto",
        target_id=expense_id,
    )
    logger.info(f"Gasto registrado por {session_user.name}: {description} — {amount:.2f}")
    return expense_id


def delete_expense(expense_id: int) -> None:
    """Borra un gasto. Exige permiso y **deja rastro** de lo borrado."""
    session_user = auth_service.require("registrar_gasto")

    with session_scope() as session:
        expense = session.get(Expense, expense_id)
        if expense is None:
            raise ExpenseError("Ese gasto ya no existe.")
        detail = (
            f"{expense.description} — {expense.amount:.2f} ({expense.category}), "
            f"del {expense.date:%d/%m/%Y}"
        )
        session.delete(expense)

    from zyra.data.models.audit import AUDIT_EXPENSE_DELETE
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_EXPENSE_DELETE, detail, target_type="gasto", target_id=expense_id
    )
    logger.warning(f"Gasto borrado por {session_user.name}: {detail}")


def totals_by_category(
    date_from: _dt.datetime, date_to: _dt.datetime
) -> list[tuple[str, float]]:
    with session_scope() as session:
        return [
            (row[0] or "Otro", row[1] or 0.0)
            for row in session.query(Expense.category, func.sum(Expense.amount))
            .filter(Expense.date >= date_from, Expense.date <= date_to)
            .group_by(Expense.category)
            .all()
        ]


def categories() -> tuple[str, ...]:
    return tuple(EXPENSE_CATEGORIES)
