"""Fiados y sus abonos."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow


class Loan(Base):
    __tablename__ = "loans"
    # Las dos pantallas de fiados filtran por `is_paid` y ordenan por fecha.
    __table_args__ = (Index("ix_loans_paid_date", "is_paid", "date_issued"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)
    #: Se conserva denormalizado: fiados anotados a un nombre suelto que
    #: nunca llegó a ser cliente del catálogo.
    customer_name = Column(String, nullable=False)
    phone = Column(String, default="")
    amount = Column(Float, nullable=False)
    amount_paid = Column(Float, default=0.0)
    date_issued = Column(DateTime, default=utcnow, index=True)
    date_paid = Column(DateTime, nullable=True)
    is_paid = Column(Boolean, default=False, index=True)
    notes = Column(String, default="")
    sale_id = Column(Integer, ForeignKey("sales.id"), nullable=True)
    external_id = Column(String, index=True, nullable=True)

    customer = relationship("Customer", back_populates="loans")
    payments = relationship(
        "LoanPayment", back_populates="loan", cascade="all, delete-orphan"
    )

    @property
    def pending(self) -> float:
        return self.amount - self.amount_paid

    def __repr__(self) -> str:
        return f"<Loan {self.customer_name} {self.pending:.2f}>"


class LoanPayment(Base):
    """Cada abono, no sólo el acumulado.

    El monolito sumaba sobre `Loan.amount_paid` y perdía el historial: no había
    forma de saber cuándo ni cuánto abonó el cliente.
    """

    __tablename__ = "loan_payments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    loan_id = Column(Integer, ForeignKey("loans.id"), index=True)
    amount = Column(Float, nullable=False)
    date = Column(DateTime, default=utcnow, index=True)
    notes = Column(String, default="")

    loan = relationship("Loan", back_populates="payments")
