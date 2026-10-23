"""Turno de caja y corte.

El control que reemplaza a la expiración de sesión. Ver el módulo
`zyra.data.models.cash` para el razonamiento.

**El efectivo esperado sólo cuenta lo que entra en efectivo.** Una venta con
tarjeta no pone dinero en el cajón; sumarla haría que todos los cortes salieran
con faltante y la gente dejaría de revisarlos, que es peor que no tenerlos.
"""

from __future__ import annotations

import datetime as _dt
import math
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from zyra.core.serialization import Serializable
from zyra.core.text import clean
from zyra.data.database import session_scope
from zyra.data.models import CashMovement, CashSession, Sale
from zyra.data.models.cash import (
    CASH_DROP,
    CASH_IN,
    CASH_MOVE_LABELS,
    CASH_OUT,
    STATUS_CLOSED,
    STATUS_OPEN,
)
from zyra.data.models.sales import PAYMENT_CASH
from zyra.services import auth_service


class CashError(Exception):
    """Error de negocio del turno de caja."""


@dataclass(frozen=True)
class CashMovementRow(Serializable):
    id: int
    date: _dt.datetime
    move_type: str
    move_label: str
    amount: float
    signed_amount: float
    reason: str
    user_name: str


@dataclass(frozen=True)
class CashSessionRow(Serializable):
    id: int
    status: str
    opened_at: _dt.datetime
    opened_by_name: str
    opening_amount: float
    closed_at: _dt.datetime | None
    closed_by_name: str
    counted_amount: float | None
    expected_amount: float | None
    #: Desglose, para que el corte se pueda revisar sin abrir la base.
    cash_sales: float
    card_sales: float
    other_sales: float
    ticket_count: int
    cash_in: float
    cash_out: float
    movements: list[CashMovementRow] = field(default_factory=list)

    @property
    def is_open(self) -> bool:
        return self.status == STATUS_OPEN

    @property
    def difference(self) -> float:
        if self.counted_amount is None or self.expected_amount is None:
            return 0.0
        return self.counted_amount - self.expected_amount

    @property
    def uncounted(self) -> bool:
        """Turno cerrado SIN contar el cajón: tiene lo esperado, pero no hay diferencia que reportar."""
        return self.status == STATUS_CLOSED and self.counted_amount is None

    @property
    def total_sales(self) -> float:
        return self.cash_sales + self.card_sales + self.other_sales


# ── Estado ───────────────────────────────────────────────────────────────


def current_session() -> CashSessionRow | None:
    """El turno abierto, si hay uno."""
    with session_scope() as db:
        entity = (
            db.query(CashSession)
            .options(joinedload(CashSession.movements))
            .filter(CashSession.status == STATUS_OPEN)
            .order_by(CashSession.opened_at.desc())
            .first()
        )
        return _to_row(db, entity) if entity else None


def is_open() -> bool:
    return current_session() is not None


def require_open(db: Session | None = None) -> CashSessionRow:
    """El turno abierto, o un error que explica qué hacer.

    Lo llama `sales_service.checkout`: sin turno abierto no se puede cobrar,
    porque esa venta no cabría en ningún corte.
    """
    if db is None:
        session = current_session()
    else:
        entity = (db.query(CashSession).filter(CashSession.status == STATUS_OPEN)
            .order_by(CashSession.opened_at.desc()).first())
        session = _to_row(db, entity) if entity is not None else None
    if session is None:
        raise CashError(
            "No hay una caja abierta. Abra la caja con el fondo inicial antes "
            "de empezar a vender."
        )
    return session


# ── Abrir y cerrar ───────────────────────────────────────────────────────


def open_session(opening_amount: float = 0.0, notes: str = "") -> CashSessionRow:
    """Abre el turno con el fondo declarado."""
    user = auth_service.require("abrir_caja")

    if not math.isfinite(opening_amount) or opening_amount < 0:
        raise CashError("El fondo inicial debe ser un número válido, mayor o igual a cero.")
    with session_scope(write=True) as db:
        if db.query(CashSession.id).filter(CashSession.status == STATUS_OPEN).first():
            raise CashError("Ya hay una caja abierta. Ciérrala antes de abrir otra.")
        entity = CashSession(
            status=STATUS_OPEN,
            opened_by_id=user.user_id,
            opened_by_name=user.name,
            opening_amount=opening_amount,
            notes=clean(notes),
        )
        db.add(entity)
        db.flush()
        row = _to_row(db, entity)

    from zyra.data.models.audit import AUDIT_CASH_OPEN
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_CASH_OPEN,
        f"Fondo inicial {opening_amount:.2f}",
        target_type="caja",
        target_id=row.id,
    )
    logger.info(f"Caja abierta por {user.name} con fondo {opening_amount:.2f}")
    return row


def close_session(counted_amount: float | None, notes: str = "") -> CashSessionRow:
    """Cierra el turno con el conteo físico y congela el corte.

    `counted_amount=None` es el cierre SIN CONTEO: se congela lo esperado pero no se inventa un conteo (ni un 0 que
    parecería un faltante). Queda registrado como "sin conteo" y no cuenta como diferencia.
    """
    user = auth_service.require("cerrar_caja")

    if counted_amount is not None and (not math.isfinite(counted_amount) or counted_amount < 0):
        raise CashError("El conteo debe ser un número válido, mayor o igual a cero.")

    with session_scope(write=True) as db:
        entity = (
            db.query(CashSession)
            .options(joinedload(CashSession.movements))
            .filter(CashSession.status == STATUS_OPEN)
            .order_by(CashSession.opened_at.desc())
            .first()
        )
        if entity is None:
            raise CashError("No hay ninguna caja abierta que cerrar.")

        totals = _totals(db, entity)
        expected = (
            (entity.opening_amount or 0.0)
            + totals["cash_sales"]
            + totals["cash_in"]
            - totals["cash_out"]
        )

        entity.status = STATUS_CLOSED
        entity.closed_at = _dt.datetime.now()
        entity.closed_by_id = user.user_id
        entity.closed_by_name = user.name
        entity.counted_amount = counted_amount
        # Se congela: si mañana se corrige una venta, el corte de hoy no debe
        # cambiar retroactivamente.
        entity.expected_amount = expected
        if notes:
            entity.notes = clean(notes)

        db.flush()
        row = _to_row(db, entity)

    from zyra.data.models.audit import AUDIT_CASH_CLOSE
    from zyra.services import audit_service

    difference = row.difference
    detail = (
        f"Cierre sin conteo, esperado {expected:.2f}"
        if counted_amount is None
        else f"Contado {counted_amount:.2f}, esperado {expected:.2f}"
    )
    if abs(difference) >= 0.01:
        detail += f", diferencia {difference:+.2f}"
    audit_service.record(
        AUDIT_CASH_CLOSE, detail, target_type="caja", target_id=row.id
    )

    if counted_amount is None:
        logger.info(f"Cierre sin conteo por {user.name}")
    elif abs(difference) >= 0.01:
        logger.warning(f"Corte con diferencia de {difference:+.2f} ({user.name})")
    else:
        logger.info(f"Corte cuadrado por {user.name}")
    return row


# ── Movimientos de efectivo ──────────────────────────────────────────────


def register_movement(
    amount: float, move_type: str = CASH_OUT, reason: str = ""
) -> CashMovementRow:
    """Entrada o salida de efectivo que no es una venta."""
    user = auth_service.require("movimiento_caja")

    if not math.isfinite(amount) or amount <= 0:
        raise CashError("El monto debe ser mayor a cero.")
    if move_type not in CASH_MOVE_LABELS:
        raise CashError(f"Tipo de movimiento desconocido: {move_type}")
    if not reason.strip():
        # Sin motivo, un retiro es indistinguible de un faltante.
        raise CashError("Escriba el motivo del movimiento.")

    with session_scope(write=True) as db:
        session = require_open(db)
        entity = CashMovement(
            session_id=session.id,
            move_type=move_type,
            amount=amount,
            reason=clean(reason),
            user_id=user.user_id,
            user_name=user.name,
        )
        db.add(entity)
        db.flush()
        row = _movement_row(entity)

    from zyra.data.models.audit import AUDIT_CASH_MOVE
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_CASH_MOVE,
        f"{row.move_label} de {amount:.2f} — {reason}",
        target_type="caja",
        target_id=session.id,
    )
    logger.info(f"{row.move_label}: {amount:.2f} ({reason}) por {user.name}")
    return row


def _record_operation_movement(db: Session, amount: float, move_type: str, reason: str) -> None:
    """Efecto de una operación autorizada, en su misma transacción.

    Sólo lo invocan abonos/enganches y devoluciones tras comprobar su permiso.
    No expone al cajero la capacidad de registrar retiros libres.
    """
    if not math.isfinite(amount) or amount <= 0 or move_type not in CASH_MOVE_LABELS:
        raise CashError("El movimiento de efectivo no es válido.")
    user = auth_service.current()
    if user is None:
        raise CashError("Inicia sesión antes de mover efectivo.")
    register = require_open(db)
    db.add(CashMovement(
        session_id=register.id, amount=amount, move_type=move_type,
        reason=clean(reason), user_id=user.user_id, user_name=user.name,
    ))
    db.flush()


# ── Consulta ─────────────────────────────────────────────────────────────


def session_history(limit: int = 60) -> list[CashSessionRow]:
    """Cortes anteriores, del más reciente al más viejo."""
    auth_service.require("ver_cortes")
    with session_scope() as db:
        entities = (
            db.query(CashSession)
            .options(joinedload(CashSession.movements))
            .order_by(CashSession.opened_at.desc())
            .limit(limit)
            .all()
        )
        return [_to_row(db, entity) for entity in entities]


def get_session(session_id: int) -> CashSessionRow | None:
    with session_scope() as db:
        entity = (
            db.query(CashSession)
            .options(joinedload(CashSession.movements))
            .filter(CashSession.id == session_id)
            .first()
        )
        return _to_row(db, entity) if entity else None


def sessions_with_difference(days: int = 30, threshold: float = 0.01) -> list[CashSessionRow]:
    """Cortes que no cuadraron. Lo primero que revisa el dueño."""
    auth_service.require("ver_cortes")
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as db:
        entities = (
            db.query(CashSession)
            .options(joinedload(CashSession.movements))
            .filter(
                CashSession.status == STATUS_CLOSED,
                CashSession.closed_at >= since,
                CashSession.counted_amount.isnot(None),
            )
            .order_by(CashSession.closed_at.desc())
            .all()
        )
        rows = [_to_row(db, entity) for entity in entities]
    return [row for row in rows if abs(row.difference) >= threshold]


# ── Internos ─────────────────────────────────────────────────────────────


def _totals(db, entity: CashSession) -> dict[str, float]:
    """Ventas y movimientos del turno, agregados en SQL."""
    started = entity.opened_at
    ended = entity.closed_at or _dt.datetime.now()

    rows = (
        db.query(
            Sale.payment_method,
            func.sum(Sale.total).label("total"),
            func.count(Sale.id).label("tickets"),
        )
        .filter(Sale.date >= started, Sale.date <= ended)
        .group_by(Sale.payment_method)
        .all()
    )

    cash_sales = card_sales = other_sales = 0.0
    tickets = 0
    for method, total, count in rows:
        total = total or 0.0
        tickets += count or 0
        if method == PAYMENT_CASH:
            cash_sales += total
        elif method == "tarjeta":
            card_sales += total
        else:
            # Fiado y transferencia no ponen efectivo en el cajón.
            other_sales += total

    cash_in = sum(m.amount for m in entity.movements if m.move_type == CASH_IN)
    cash_out = sum(
        m.amount for m in entity.movements if m.move_type in (CASH_OUT, CASH_DROP)
    )

    return {
        "cash_sales": cash_sales,
        "card_sales": card_sales,
        "other_sales": other_sales,
        "tickets": tickets,
        "cash_in": cash_in,
        "cash_out": cash_out,
    }


def _to_row(db, entity: CashSession) -> CashSessionRow:
    totals = _totals(db, entity)
    return CashSessionRow(
        id=entity.id,
        status=entity.status,
        opened_at=entity.opened_at,
        opened_by_name=entity.opened_by_name or "—",
        opening_amount=entity.opening_amount or 0.0,
        closed_at=entity.closed_at,
        closed_by_name=entity.closed_by_name or "",
        counted_amount=entity.counted_amount,
        expected_amount=entity.expected_amount,
        cash_sales=totals["cash_sales"],
        card_sales=totals["card_sales"],
        other_sales=totals["other_sales"],
        ticket_count=int(totals["tickets"]),
        cash_in=totals["cash_in"],
        cash_out=totals["cash_out"],
        movements=[_movement_row(m) for m in entity.movements],
    )


def _movement_row(entity: CashMovement) -> CashMovementRow:
    return CashMovementRow(
        id=entity.id,
        date=entity.date,
        move_type=entity.move_type,
        move_label=CASH_MOVE_LABELS.get(entity.move_type, entity.move_type),
        amount=entity.amount,
        signed_amount=entity.signed_amount,
        reason=entity.reason or "",
        user_name=entity.user_name or "—",
    )


def expected_now() -> float:
    """Cuánto efectivo debería haber en el cajón ahora mismo.

    **No enseñar este número antes de contar.** Si el cajero ve el esperado
    primero, "cuenta hacia" él: cuadra el conteo con lo que la pantalla dice en
    vez de con lo que hay, y el corte deja de detectar nada. Por eso el
    diálogo de cierre pide el conteo a ciegas y sólo después revela la
    diferencia (`settings.blind_cash_count`).

    Sirve para el arqueo del propio dueño y para la pantalla de caja cuando ya
    se cerró el turno.
    """
    session = current_session()
    if session is None:
        return 0.0
    return (
        session.opening_amount
        + session.cash_sales
        + session.cash_in
        - session.cash_out
    )
