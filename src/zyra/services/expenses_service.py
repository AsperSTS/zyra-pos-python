"""Gastos del negocio."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from loguru import logger
from sqlalchemy import extract, func

from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Expense


class ExpenseError(Exception):
    """Error de negocio al registrar un gasto."""


@dataclass(frozen=True)
class ExpenseRow(Serializable):
    id: int
    date: _dt.datetime
    description: str
    category: str
    amount: float


def list_expenses(limit: int = 100) -> list[ExpenseRow]:
    with session_scope() as session:
        rows = (
            session.query(Expense).order_by(Expense.date.desc()).limit(limit).all()
        )
        return [
            ExpenseRow(e.id, e.date, e.description, e.category or "Otro", e.amount)
            for e in rows
        ]


def month_total(when: _dt.date | None = None) -> float:
    """Suma del mes en SQL, no en Python.

    El monolito sumaba sobre los 100 gastos más recientes, así que en un negocio
    con muchos movimientos el 'total del mes' salía incompleto.
    """
    when = when or _dt.date.today()
    with session_scope() as session:
        return (
            session.query(func.sum(Expense.amount))
            .filter(
                extract("year", Expense.date) == when.year,
                extract("month", Expense.date) == when.month,
            )
            .scalar()
            or 0.0
        )


def add_expense(description: str, amount: float, category: str = "Otro") -> int:
    description = description.strip()
    if not description:
        raise ExpenseError("La descripción es obligatoria.")
    if amount <= 0:
        raise ExpenseError("El monto debe ser mayor a cero.")

    with session_scope() as session:
        expense = Expense(description=description, amount=amount, category=category)
        session.add(expense)
        session.flush()
        logger.info(f"Gasto registrado: {description} — {amount:.2f}")
        return expense.id


def delete_expense(expense_id: int) -> None:
    with session_scope() as session:
        expense = session.get(Expense, expense_id)
        if expense is not None:
            session.delete(expense)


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
