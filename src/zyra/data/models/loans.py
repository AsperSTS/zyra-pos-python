"""Fiados y créditos a plazos.

**Son la misma cosa con distinto plazo**, y por eso comparten modelo:

- Un **fiado** es un crédito de plazo *flexible*: "me debe 150, me paga cuando
  pueda". Sin calendario.
- Un **crédito a plazos** es de plazo *fijo*: un teléfono de $4 000 en 8
  quincenas de $500. Con calendario.

Tener dos modelos paralelos habría significado dos pantallas, dos formas de
abonar y dos juegos de insights para responder la misma pregunta del dueño:
"¿quién me debe y cuánto?".
"""

from __future__ import annotations

import datetime as _dt

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.core.money import diff_pesos, to_cents
from zyra.data.base import Base, utcnow
from zyra.data.types import Money

#: Cómo se pactó el pago.
TERM_FLEXIBLE = "flexible"  # el fiado de toda la vida
TERM_FIXED = "fijo"  # N pagos con fecha

TERM_LABELS = {
    TERM_FLEXIBLE: "Abona cuando puede",
    TERM_FIXED: "Pagos fijos",
}

#: Cada cuánto toca pagar en un plazo fijo.
FREQ_WEEKLY = "semanal"
FREQ_BIWEEKLY = "quincenal"
FREQ_MONTHLY = "mensual"

FREQUENCY_LABELS = {
    FREQ_WEEKLY: "Cada semana",
    FREQ_BIWEEKLY: "Cada quincena",
    FREQ_MONTHLY: "Cada mes",
}

#: Días que suma cada frecuencia. El mes se maneja aparte, con calendario real.
FREQUENCY_DAYS = {FREQ_WEEKLY: 7, FREQ_BIWEEKLY: 15}

INSTALLMENT_PENDING = "pendiente"
INSTALLMENT_PARTIAL = "parcial"
INSTALLMENT_PAID = "pagada"


def add_period(start: _dt.date, frequency: str, periods: int) -> _dt.date:
    """Fecha de vencimiento del pago número `periods`.

    El mes se suma por calendario, no por 30 días: si el crédito arranca un 31,
    los vencimientos caen 28/30/31 según el mes, que es como la gente lo
    entiende ("el último de cada mes").
    """
    if frequency == FREQ_MONTHLY:
        month_index = start.month - 1 + periods
        year = start.year + month_index // 12
        month = month_index % 12 + 1
        # Un 31 de enero + 1 mes es el 28/29 de febrero, no el 3 de marzo.
        import calendar

        day = min(start.day, calendar.monthrange(year, month)[1])
        return _dt.date(year, month, day)
    return start + _dt.timedelta(days=FREQUENCY_DAYS.get(frequency, 7) * periods)


class Loan(Base):
    __tablename__ = "loans"
    __table_args__ = (
        Index("ix_loans_paid_date", "is_paid", "date_issued"),
        # La pantalla de créditos ordena por lo que vence primero.
        Index("ix_loans_paid_due", "is_paid", "next_due_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True)
    #: Se conserva denormalizado: fiados anotados a un nombre suelto que
    #: nunca llegó a ser cliente del catálogo.
    customer_name = Column(String, nullable=False)
    phone = Column(String, default="")
    amount = Column(Money, nullable=False)
    amount_paid = Column(Money, default=0.0)
    date_issued = Column(DateTime, default=utcnow, index=True)
    date_paid = Column(DateTime, nullable=True)
    is_paid = Column(Boolean, default=False, index=True)
    notes = Column(String, default="")
    sale_id = Column(Integer, ForeignKey("sales.id"), nullable=True)
    external_id = Column(String, index=True, nullable=True)

    # ── Plazos ───────────────────────────────────────────────────────────
    term_type = Column(String, default=TERM_FLEXIBLE, nullable=False, index=True)
    #: Enganche. Ya viene descontado de `amount`: `amount` es lo que queda a
    #: crédito, no el precio del artículo.
    down_payment = Column(Money, default=0.0)
    installment_count = Column(Integer, default=0)
    frequency = Column(String, default=FREQ_BIWEEKLY)
    #: Vencimiento del pago más próximo sin liquidar. Denormalizado para poder
    #: ordenar y filtrar por él sin recorrer el calendario de cada crédito.
    next_due_date = Column(DateTime, nullable=True, index=True)
    #: Qué se llevó. En un teléfono a meses, saberlo importa.
    item_description = Column(String, default="")

    customer = relationship("Customer", back_populates="loans")
    payments = relationship(
        "LoanPayment", back_populates="loan", cascade="all, delete-orphan"
    )
    installments = relationship(
        "LoanInstallment",
        back_populates="loan",
        cascade="all, delete-orphan",
        order_by="LoanInstallment.number",
    )

    @property
    def pending(self) -> float:
        return diff_pesos(self.amount or 0.0, self.amount_paid or 0.0)

    @property
    def is_fixed_term(self) -> bool:
        return self.term_type == TERM_FIXED

    @property
    def term_label(self) -> str:
        if not self.is_fixed_term:
            return TERM_LABELS[TERM_FLEXIBLE]
        frequency = FREQUENCY_LABELS.get(self.frequency, self.frequency)
        return f"{self.installment_count} pagos · {frequency.lower()}"

    @property
    def days_overdue(self) -> int:
        """Días de atraso del pago más próximo. 0 si está al corriente."""
        if self.is_paid or self.next_due_date is None:
            return 0
        delta = (_dt.datetime.now().date() - self.next_due_date.date()).days
        return max(0, delta)

    @property
    def is_overdue(self) -> bool:
        return self.days_overdue > 0

    def __repr__(self) -> str:
        return f"<Loan {self.customer_name} {self.pending:.2f}>"


class LoanInstallment(Base):
    """Un pago del calendario de un crédito a plazo fijo.

    Sólo existen para `TERM_FIXED`. Un fiado flexible no tiene calendario: se
    abona contra el saldo y ya.
    """

    __tablename__ = "loan_installments"
    __table_args__ = (Index("ix_installments_loan_due", "loan_id", "due_date"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    loan_id = Column(Integer, ForeignKey("loans.id"), index=True, nullable=False)
    #: 1, 2, 3... como los ve el cliente ("voy en el pago 3 de 8").
    number = Column(Integer, nullable=False)
    due_date = Column(DateTime, nullable=False, index=True)
    amount = Column(Money, nullable=False)
    paid_amount = Column(Money, default=0.0)
    status = Column(String, default=INSTALLMENT_PENDING, index=True)
    paid_at = Column(DateTime, nullable=True)

    loan = relationship("Loan", back_populates="installments")

    @property
    def pending(self) -> float:
        return max(0.0, diff_pesos(self.amount or 0.0, self.paid_amount or 0.0))

    @property
    def is_paid(self) -> bool:
        return self.status == INSTALLMENT_PAID

    @property
    def days_overdue(self) -> int:
        if self.is_paid:
            return 0
        return max(0, (_dt.datetime.now().date() - self.due_date.date()).days)

    def refresh_status(self) -> None:
        # En centavos enteros no hay residuos que tolerar: el último pago del calendario ya absorbe el redondeo.
        paid = to_cents(self.paid_amount or 0.0)
        if paid >= to_cents(self.amount or 0.0):
            self.status = INSTALLMENT_PAID
            self.paid_at = self.paid_at or _dt.datetime.now()
        elif paid > 0:
            self.status = INSTALLMENT_PARTIAL
        else:
            self.status = INSTALLMENT_PENDING


class LoanPayment(Base):
    """Cada abono, no sólo el acumulado.

    El monolito sumaba sobre `Loan.amount_paid` y perdía el historial: no había
    forma de saber cuándo ni cuánto abonó el cliente.
    """

    __tablename__ = "loan_payments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    loan_id = Column(Integer, ForeignKey("loans.id"), index=True)
    amount = Column(Money, nullable=False)
    date = Column(DateTime, default=utcnow, index=True)
    notes = Column(String, default="")
    #: Quién recibió el dinero. Un abono es efectivo que entra a la caja.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_name = Column(String, default="")

    loan = relationship("Loan", back_populates="payments")
