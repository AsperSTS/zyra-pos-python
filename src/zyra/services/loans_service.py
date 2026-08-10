"""Fiados: alta, abonos y liquidación."""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from loguru import logger
from sqlalchemy import func

from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Customer, Loan, LoanPayment


class LoanError(Exception):
    """Error de negocio de fiados (abono mayor al saldo, etc.)."""


@dataclass(frozen=True)
class LoanRow(Serializable):
    id: int
    customer_name: str
    phone: str
    amount: float
    amount_paid: float
    date_issued: _dt.datetime
    date_paid: _dt.datetime | None
    is_paid: bool
    notes: str

    @property
    def pending(self) -> float:
        return self.amount - self.amount_paid

    @property
    def days_old(self) -> int:
        return (_dt.date.today() - self.date_issued.date()).days


def _to_row(loan: Loan) -> LoanRow:
    return LoanRow(
        id=loan.id,
        customer_name=loan.customer_name,
        phone=loan.phone or "",
        amount=loan.amount or 0.0,
        amount_paid=loan.amount_paid or 0.0,
        date_issued=loan.date_issued,
        date_paid=loan.date_paid,
        is_paid=bool(loan.is_paid),
        notes=loan.notes or "",
    )


def list_pending(limit: int | None = None) -> list[LoanRow]:
    with session_scope() as session:
        query = (
            session.query(Loan)
            .filter(Loan.is_paid.is_(False))
            .order_by(Loan.date_issued.asc())
        )
        if limit:
            query = query.limit(limit)
        return [_to_row(loan) for loan in query.all()]


def list_paid(limit: int = 50) -> list[LoanRow]:
    with session_scope() as session:
        results = (
            session.query(Loan)
            .filter(Loan.is_paid.is_(True))
            .order_by(Loan.date_paid.desc())
            .limit(limit)
            .all()
        )
        return [_to_row(loan) for loan in results]


def total_pending() -> float:
    with session_scope() as session:
        return (
            session.query(func.sum(Loan.amount - Loan.amount_paid))
            .filter(Loan.is_paid.is_(False))
            .scalar()
            or 0.0
        )


def create_loan(
    customer_name: str, amount: float, phone: str = "", notes: str = ""
) -> int:
    customer_name = customer_name.strip()
    if not customer_name:
        raise LoanError("El nombre del cliente es obligatorio.")
    if amount <= 0:
        raise LoanError("El monto debe ser mayor a cero.")

    with session_scope() as session:
        customer = session.query(Customer).filter(Customer.name == customer_name).first()
        if customer is None:
            customer = Customer(name=customer_name, phone=phone)
            session.add(customer)
            session.flush()
        elif phone and not customer.phone:
            customer.phone = phone

        loan = Loan(
            customer_id=customer.id,
            customer_name=customer_name,
            phone=phone,
            amount=amount,
            notes=notes,
        )
        session.add(loan)
        session.flush()
        logger.info(f"Fiado: {customer_name} — {amount:.2f}")
        return loan.id


def register_payment(loan_id: int, amount: float, notes: str = "") -> LoanRow:
    """Abona y liquida automáticamente si el saldo llega a cero."""
    if amount <= 0:
        raise LoanError("El abono debe ser mayor a cero.")

    with session_scope() as session:
        loan = session.get(Loan, loan_id)
        if loan is None:
            raise LoanError("El fiado ya no existe.")
        pending = (loan.amount or 0.0) - (loan.amount_paid or 0.0)
        if amount > pending + 0.001:
            raise LoanError(
                f"El abono ({amount:.2f}) excede el saldo pendiente ({pending:.2f})."
            )

        loan.amount_paid = (loan.amount_paid or 0.0) + amount
        session.add(LoanPayment(loan_id=loan.id, amount=amount, notes=notes))

        if abs(loan.amount - loan.amount_paid) < 0.01:
            loan.is_paid = True
            loan.date_paid = _dt.datetime.now()
        logger.info(f"Abono de {amount:.2f} al fiado #{loan_id}")
        return _to_row(loan)


def mark_paid(loan_id: int) -> None:
    with session_scope() as session:
        loan = session.get(Loan, loan_id)
        if loan is None:
            raise LoanError("El fiado ya no existe.")
        remaining = (loan.amount or 0.0) - (loan.amount_paid or 0.0)
        if remaining > 0:
            session.add(
                LoanPayment(loan_id=loan.id, amount=remaining, notes="Liquidación")
            )
        loan.amount_paid = loan.amount
        loan.is_paid = True
        loan.date_paid = _dt.datetime.now()
        logger.info(f"Fiado #{loan_id} liquidado.")


def payment_history(loan_id: int) -> list[tuple[_dt.datetime, float, str]]:
    with session_scope() as session:
        rows = (
            session.query(LoanPayment)
            .filter(LoanPayment.loan_id == loan_id)
            .order_by(LoanPayment.date.desc())
            .all()
        )
        return [(p.date, p.amount, p.notes or "") for p in rows]
