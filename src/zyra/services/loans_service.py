"""Fiados y créditos a plazos: alta, abonos, calendario y seguimiento.

Un fiado y un crédito a plazos son lo mismo con distinto plazo; ver
`zyra.data.models.loans` para el razonamiento.
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import selectinload

from zyra.core.money import diff_pesos, from_cents, split_pesos, sum_pesos, to_cents
from zyra.core.serialization import Serializable
from zyra.core.text import clean
from zyra.data.database import session_scope
from zyra.data.models import Customer, Loan, LoanInstallment, LoanPayment
from zyra.data.models.loans import (
    FREQ_BIWEEKLY,
    FREQUENCY_LABELS,
    INSTALLMENT_PAID,
    TERM_FIXED,
    TERM_FLEXIBLE,
    TERM_LABELS,
    add_period,
)
from zyra.services import auth_service


class LoanError(Exception):
    """Error de negocio de fiados (abono mayor al saldo, plazo inválido...)."""


@dataclass(frozen=True)
class InstallmentRow(Serializable):
    id: int
    number: int
    due_date: _dt.datetime
    amount: float
    paid_amount: float
    status: str
    days_overdue: int

    @property
    def pending(self) -> float:
        return max(0.0, diff_pesos(self.amount, self.paid_amount))

    @property
    def is_paid(self) -> bool:
        return self.status == INSTALLMENT_PAID


@dataclass(frozen=True)
class PaymentRow(Serializable):
    id: int
    date: _dt.datetime
    amount: float
    notes: str
    user_name: str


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
    term_type: str = TERM_FLEXIBLE
    term_label: str = ""
    down_payment: float = 0.0
    installment_count: int = 0
    frequency: str = FREQ_BIWEEKLY
    next_due_date: _dt.datetime | None = None
    days_overdue: int = 0
    item_description: str = ""
    installments: list[InstallmentRow] = field(default_factory=list)

    @property
    def pending(self) -> float:
        return diff_pesos(self.amount, self.amount_paid)

    @property
    def days_old(self) -> int:
        return (_dt.date.today() - self.date_issued.date()).days

    @property
    def is_fixed_term(self) -> bool:
        return self.term_type == TERM_FIXED

    @property
    def is_overdue(self) -> bool:
        return self.days_overdue > 0

    @property
    def installments_paid(self) -> int:
        return sum(1 for i in self.installments if i.is_paid)

    @property
    def progress_label(self) -> str:
        """"Pago 3 de 8" — como lo cuenta el cliente."""
        if not self.is_fixed_term or not self.installments:
            return ""
        return f"Pago {self.installments_paid + 1} de {len(self.installments)}"


def _to_row(loan: Loan, with_installments: bool = False) -> LoanRow:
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
        term_type=loan.term_type or TERM_FLEXIBLE,
        term_label=loan.term_label,
        down_payment=loan.down_payment or 0.0,
        installment_count=loan.installment_count or 0,
        frequency=loan.frequency or FREQ_BIWEEKLY,
        next_due_date=loan.next_due_date,
        days_overdue=loan.days_overdue,
        item_description=loan.item_description or "",
        installments=(
            [_installment_row(i) for i in loan.installments] if with_installments else []
        ),
    )


def _installment_row(entity: LoanInstallment) -> InstallmentRow:
    return InstallmentRow(
        id=entity.id,
        number=entity.number,
        due_date=entity.due_date,
        amount=entity.amount or 0.0,
        paid_amount=entity.paid_amount or 0.0,
        status=entity.status,
        days_overdue=entity.days_overdue,
    )


def _loans(session):
    """Consulta con el calendario ya cargado, para evitar el N+1."""
    return session.query(Loan).options(selectinload(Loan.installments))


# ── Consulta ─────────────────────────────────────────────────────────────


def list_pending(limit: int | None = None) -> list[LoanRow]:
    with session_scope() as session:
        query = (
            _loans(session)
            .filter(Loan.is_paid.is_(False))
            .order_by(Loan.date_issued.asc())
        )
        if limit:
            query = query.limit(limit)
        return [_to_row(loan, with_installments=True) for loan in query.all()]


def list_paid(limit: int = 50) -> list[LoanRow]:
    with session_scope() as session:
        rows = (
            _loans(session)
            .filter(Loan.is_paid.is_(True))
            .order_by(Loan.date_paid.desc())
            .limit(limit)
            .all()
        )
        return [_to_row(loan) for loan in rows]


def get_loan(loan_id: int) -> LoanRow | None:
    with session_scope() as session:
        loan = _loans(session).filter(Loan.id == loan_id).first()
        return _to_row(loan, with_installments=True) if loan else None


def total_pending() -> float:
    with session_scope() as session:
        return (
            session.query(func.sum(Loan.amount - Loan.amount_paid))
            .filter(Loan.is_paid.is_(False))
            .scalar()
            or 0.0
        )


def list_overdue() -> list[LoanRow]:
    """Créditos con un pago vencido, del más atrasado al menos.

    Es la pantalla que el dueño abre en la mañana: a quién hay que marcarle
    hoy.
    """
    today = _dt.datetime.now()
    with session_scope() as session:
        rows = (
            _loans(session)
            .filter(
                Loan.is_paid.is_(False),
                Loan.next_due_date.isnot(None),
                Loan.next_due_date < today,
            )
            .order_by(Loan.next_due_date.asc())
            .all()
        )
        return [_to_row(loan, with_installments=True) for loan in rows]


def list_due_soon(days: int = 7) -> list[LoanRow]:
    """Lo que vence en los próximos días. Para recordarle al cliente antes."""
    now = _dt.datetime.now()
    until = now + _dt.timedelta(days=days)
    with session_scope() as session:
        rows = (
            _loans(session)
            .filter(
                Loan.is_paid.is_(False),
                Loan.next_due_date.isnot(None),
                Loan.next_due_date >= now,
                Loan.next_due_date <= until,
            )
            .order_by(Loan.next_due_date.asc())
            .all()
        )
        return [_to_row(loan, with_installments=True) for loan in rows]


def schedule(loan_id: int) -> list[InstallmentRow]:
    """El calendario de pagos de un crédito."""
    with session_scope() as session:
        rows = (
            session.query(LoanInstallment)
            .filter(LoanInstallment.loan_id == loan_id)
            .order_by(LoanInstallment.number)
            .all()
        )
        return [_installment_row(i) for i in rows]


def payment_history(loan_id: int) -> list[PaymentRow]:
    with session_scope() as session:
        rows = (
            session.query(LoanPayment)
            .filter(LoanPayment.loan_id == loan_id)
            .order_by(LoanPayment.date.desc())
            .all()
        )
        return [
            PaymentRow(
                id=p.id,
                date=p.date,
                amount=p.amount,
                notes=p.notes or "",
                user_name=p.user_name or "—",
            )
            for p in rows
        ]


# ── Alta ─────────────────────────────────────────────────────────────────


def create_loan(
    customer_name: str, amount: float, phone: str = "", notes: str = ""
) -> int:
    """Fiado de toda la vida: abona cuando puede, sin calendario."""
    auth_service.require("crear_fiado")
    return _create(
        customer_name=customer_name,
        amount=amount,
        phone=phone,
        notes=notes,
        term_type=TERM_FLEXIBLE,
    )


def create_credit(
    customer_name: str,
    total_amount: float,
    installment_count: int,
    frequency: str = FREQ_BIWEEKLY,
    down_payment: float = 0.0,
    phone: str = "",
    item_description: str = "",
    notes: str = "",
    first_due_date: _dt.date | None = None,
    sale_id: int | None = None,
) -> int:
    """Crédito a plazo fijo: un teléfono en 8 quincenas.

    `total_amount` es el precio del artículo. El enganche se descuenta: lo que
    queda a crédito es `total_amount - down_payment`, y eso es lo que se
    reparte en el calendario.
    """
    auth_service.require("crear_credito")

    if installment_count < 1:
        raise LoanError("Un crédito a plazos necesita al menos un pago.")
    if installment_count > 60:
        raise LoanError("Máximo 60 pagos.")
    if frequency not in FREQUENCY_LABELS:
        raise LoanError(f"Frecuencia desconocida: {frequency}")
    if not math.isfinite(total_amount) or not math.isfinite(down_payment) or down_payment < 0:
        raise LoanError("El enganche no puede ser negativo.")
    if to_cents(down_payment) >= to_cents(total_amount):
        raise LoanError(
            "El enganche cubre el total: no hace falta crédito, es una venta "
            "de contado."
        )

    financed = diff_pesos(total_amount, down_payment)
    return _create(
        customer_name=customer_name,
        amount=financed,
        phone=phone,
        notes=notes,
        term_type=TERM_FIXED,
        down_payment=down_payment,
        installment_count=installment_count,
        frequency=frequency,
        item_description=item_description,
        first_due_date=first_due_date,
        sale_id=sale_id,
    )


def _create(
    customer_name: str,
    amount: float,
    phone: str = "",
    notes: str = "",
    term_type: str = TERM_FLEXIBLE,
    down_payment: float = 0.0,
    installment_count: int = 0,
    frequency: str = FREQ_BIWEEKLY,
    item_description: str = "",
    first_due_date: _dt.date | None = None,
    sale_id: int | None = None,
) -> int:
    customer_name = customer_name.strip()
    if not customer_name:
        raise LoanError("El nombre del cliente es obligatorio.")
    if not math.isfinite(amount) or amount <= 0:
        raise LoanError("El monto debe ser mayor a cero.")

    with session_scope(write=True) as session:
        customer = (
            session.query(Customer).filter(Customer.name == customer_name).first()
        )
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
            notes=clean(notes),
            term_type=term_type,
            down_payment=down_payment,
            installment_count=installment_count,
            frequency=frequency,
            item_description=clean(item_description),
            sale_id=sale_id,
        )
        session.add(loan)
        session.flush()

        if term_type == TERM_FIXED:
            _build_schedule(session, loan, first_due_date)
        if down_payment > 0:
            _cash_receipt(session, down_payment, f"Enganche del crédito #{loan.id}")

        loan_id = loan.id
        label = (
            f"{installment_count} pagos" if term_type == TERM_FIXED else "fiado"
        )
        logger.info(f"Crédito ({label}): {customer_name} — {amount:.2f}")
        return loan_id


def _build_schedule(session, loan: Loan, first_due_date: _dt.date | None) -> None:
    """Genera el calendario y ajusta el redondeo en el último pago.

    Repartir 1 000 entre 3 da 333.33, y 3 × 333.33 = 999.99: faltaría un
    centavo para siempre y el crédito nunca se liquidaría solo. El residuo se
    carga al último pago.
    """
    start = first_due_date or _dt.date.today()
    count = loan.installment_count
    amounts = split_pesos(loan.amount, count)  # en centavos exactos; el último pago absorbe el residuo

    for number in range(1, count + 1):
        # El primer pago vence en `start`; los demás, un período después.
        due = add_period(start, loan.frequency, number - 1)
        amount = amounts[number - 1]
        session.add(
            LoanInstallment(
                loan_id=loan.id,
                number=number,
                due_date=_dt.datetime.combine(due, _dt.time.min),
                amount=amount,
            )
        )

    loan.next_due_date = _dt.datetime.combine(start, _dt.time.min)


# ── Abonos ───────────────────────────────────────────────────────────────


def _cash_receipt(db, amount: float, reason: str) -> None:
    from zyra.data.models.cash import CASH_IN
    from zyra.services import cash_service

    try:
        cash_service._record_operation_movement(db, amount, CASH_IN, reason)
    except cash_service.CashError as exc:
        raise LoanError(str(exc)) from exc


def register_payment(loan_id: int, amount: float, notes: str = "") -> LoanRow:
    """Abona y liquida automáticamente si el saldo llega a cero.

    En un crédito a plazo fijo el abono se aplica **al pago más viejo sin
    liquidar primero**, y lo que sobre pasa al siguiente. Es lo que la gente
    espera: si debes dos quincenas y pagas una y media, quedas al corriente de
    la primera y debiendo media de la segunda.
    """
    auth_service.require("cobrar_fiado")

    if not math.isfinite(amount) or to_cents(amount) <= 0:
        raise LoanError("El abono debe ser mayor a cero.")
    amount = from_cents(to_cents(amount))  # centavos enteros: lo que se abona es lo que se guarda

    session_user = auth_service.current()

    with session_scope(write=True) as session:
        loan = (
            session.query(Loan)
            .options(selectinload(Loan.installments))
            .filter(Loan.id == loan_id)
            .first()
        )
        if loan is None:
            raise LoanError("El crédito ya no existe.")

        pending = diff_pesos(loan.amount or 0.0, loan.amount_paid or 0.0)
        if to_cents(amount) > to_cents(pending):
            raise LoanError(
                f"El abono ({amount:.2f}) excede el saldo pendiente ({pending:.2f})."
            )

        loan.amount_paid = sum_pesos(loan.amount_paid or 0.0, amount)
        session.add(
            LoanPayment(
                loan_id=loan.id,
                amount=amount,
                notes=clean(notes),
                user_id=session_user.user_id if session_user else None,
                user_name=session_user.name if session_user else "",
            )
        )

        if loan.is_fixed_term:
            _apply_to_installments(loan, amount)

        if to_cents(loan.amount) == to_cents(loan.amount_paid):  # exacto: un centavo que falta sigue siendo deuda
            loan.is_paid = True
            loan.date_paid = _dt.datetime.now()
            loan.next_due_date = None

        _cash_receipt(session, amount, f"Abono al crédito #{loan.id}")
        row = _to_row(loan, with_installments=True)

    logger.info(f"Abono de {amount:.2f} al crédito #{loan_id}")
    return row


def _apply_to_installments(loan: Loan, amount: float) -> None:
    """Reparte el abono sobre el calendario, del pago más viejo al más nuevo."""
    remaining = amount
    for installment in sorted(loan.installments, key=lambda i: i.number):
        if to_cents(remaining) <= 0:
            break
        if installment.is_paid:
            continue
        applied = min(remaining, installment.pending)
        installment.paid_amount = sum_pesos(installment.paid_amount or 0.0, applied)
        installment.refresh_status()
        remaining = diff_pesos(remaining, applied)

    _refresh_next_due(loan)


def _refresh_next_due(loan: Loan) -> None:
    """Recalcula el vencimiento más próximo sin liquidar."""
    pendientes = [i for i in loan.installments if not i.is_paid]
    loan.next_due_date = (
        min(pendientes, key=lambda i: i.number).due_date if pendientes else None
    )


def mark_paid(loan_id: int) -> None:
    """Liquida el saldo completo de un jalón."""
    auth_service.require("cobrar_fiado")
    session_user = auth_service.current()

    with session_scope(write=True) as session:
        loan = (
            session.query(Loan)
            .options(selectinload(Loan.installments))
            .filter(Loan.id == loan_id)
            .first()
        )
        if loan is None:
            raise LoanError("El crédito ya no existe.")

        remaining = diff_pesos(loan.amount or 0.0, loan.amount_paid or 0.0)
        if to_cents(remaining) > 0:
            session.add(
                LoanPayment(
                    loan_id=loan.id,
                    amount=remaining,
                    notes="Liquidación",
                    user_id=session_user.user_id if session_user else None,
                    user_name=session_user.name if session_user else "",
                )
            )
            if loan.is_fixed_term:
                _apply_to_installments(loan, remaining)
            _cash_receipt(session, remaining, f"Liquidación del crédito #{loan.id}")

        loan.amount_paid = loan.amount
        loan.is_paid = True
        loan.date_paid = _dt.datetime.now()
        loan.next_due_date = None
        logger.info(f"Crédito #{loan_id} liquidado.")


# ── Resumen ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CreditSummary(Serializable):
    """Lo que se enseña arriba de la pantalla de créditos."""

    total_pending: float
    overdue_amount: float
    overdue_count: int
    due_soon_count: int
    active_count: int
    fixed_term_count: int


def summary(days_ahead: int = 7) -> CreditSummary:
    pending = list_pending()
    overdue = [loan for loan in pending if loan.is_overdue]
    now = _dt.datetime.now()
    until = now + _dt.timedelta(days=days_ahead)
    due_soon = [
        loan
        for loan in pending
        if loan.next_due_date is not None and now <= loan.next_due_date <= until
    ]

    return CreditSummary(
        total_pending=sum_pesos(*(loan.pending for loan in pending)),
        overdue_amount=sum_pesos(*(loan.pending for loan in overdue)),
        overdue_count=len(overdue),
        due_soon_count=len(due_soon),
        active_count=len(pending),
        fixed_term_count=sum(1 for loan in pending if loan.is_fixed_term),
    )


def term_options() -> list[tuple[str, str]]:
    """(valor, etiqueta) para los selectores de la UI."""
    return list(TERM_LABELS.items())


def frequency_options() -> list[tuple[str, str]]:
    return list(FREQUENCY_LABELS.items())


def preview_schedule(
    total_amount: float,
    installment_count: int,
    frequency: str = FREQ_BIWEEKLY,
    down_payment: float = 0.0,
    first_due_date: _dt.date | None = None,
) -> list[InstallmentRow]:
    """Calendario tentativo, **sin guardar nada**.

    Para que el cliente vea "8 pagos de $437.50, el primero el 25 de agosto"
    antes de aceptar.
    """
    if installment_count < 1:
        return []

    financed = diff_pesos(total_amount, down_payment)
    if to_cents(financed) <= 0:
        return []

    start = first_due_date or _dt.date.today()
    amounts = split_pesos(financed, installment_count)

    rows = []
    for number in range(1, installment_count + 1):
        due = add_period(start, frequency, number - 1)
        amount = amounts[number - 1]
        rows.append(
            InstallmentRow(
                id=0,
                number=number,
                due_date=_dt.datetime.combine(due, _dt.time.min),
                amount=amount,
                paid_amount=0.0,
                status="pendiente",
                days_overdue=0,
            )
        )
    return rows


def customer_names(limit: int = 200) -> list[str]:
    """Nombres de clientes que ya tienen o tuvieron crédito, para autocompletar.

    Así "DOÑA MARY" no se captura una vez como "DOÑA MARY" y otra como
    "SRA MARY", que partiría su historial en dos clientes.
    """
    with session_scope() as session:
        rows = (
            session.query(Customer.name)
            .order_by(Customer.name)
            .limit(limit)
            .all()
        )
        return [name for (name,) in rows if name]
