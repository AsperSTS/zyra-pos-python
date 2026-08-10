"""Gastos del negocio, para calcular utilidad real."""

from __future__ import annotations

from sqlalchemy import Column, DateTime, Float, Index, Integer, String

from zyra.data.base import Base, utcnow

EXPENSE_CATEGORIES = (
    "Renta",
    "Compras",
    "Servicios",
    "Empleados",
    "Transporte",
    "Mantenimiento",
    "Otro",
)


class Expense(Base):
    __tablename__ = "expenses"
    # Los gastos se leen por rango de fecha y se agrupan por categoría.
    __table_args__ = (Index("ix_expenses_date_category", "date", "category"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(DateTime, default=utcnow, index=True)
    description = Column(String, nullable=False)
    amount = Column(Float, nullable=False)
    category = Column(String, default="Otro")
    external_id = Column(String, index=True, nullable=True)
