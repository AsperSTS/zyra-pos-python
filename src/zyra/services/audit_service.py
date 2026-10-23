"""Escritura y consulta de la bitácora de auditoría.

Regla de oro: **auditar nunca debe tumbar la operación**. Si por lo que sea no
se puede escribir la bitácora, se registra el problema en el log y la venta
sigue. Un cajero no puede quedarse sin cobrar porque falló un registro
secundario.
"""

from __future__ import annotations

import datetime as _dt
from contextlib import nullcontext
from dataclasses import dataclass

from loguru import logger

from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models.audit import AUDIT_LABELS, AUDIT_SENSITIVE, AuditEntry


@dataclass(frozen=True)
class AuditRow(Serializable):
    id: int
    date: _dt.datetime
    action: str
    action_label: str
    user_name: str
    detail: str
    target_type: str
    target_id: int | None
    sensitive: bool


def record(
    action: str,
    detail: str = "",
    target_type: str = "",
    target_id: int | None = None,
    user_id: int | None = None,
    user_name: str | None = None,
) -> None:
    """Anota una acción. No lanza nunca.

    Si `user_id`/`user_name` se omiten se toman de la sesión activa. Se pasan
    explícitos en el login fallido, donde todavía no hay sesión.
    """
    try:
        if user_id is None or user_name is None:
            from zyra.services import auth_service

            session = auth_service.current()
            if session is not None:
                user_id = user_id if user_id is not None else session.user_id
                user_name = user_name if user_name is not None else session.name

        with session_scope() as db:
            db.add(
                AuditEntry(
                    action=action,
                    user_id=user_id,
                    user_name=(user_name or "—")[:120],
                    target_type=target_type,
                    target_id=target_id,
                    detail=detail[:500],
                )
            )
    except Exception:
        # A propósito: la bitácora es secundaria a la operación.
        logger.exception(f"No se pudo escribir la bitácora ({action})")


def history(
    days: int = 30,
    action: str | None = None,
    user_id: int | None = None,
    only_sensitive: bool = False,
    limit: int = 500,
) -> list[AuditRow]:
    since = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as db:
        query = db.query(AuditEntry).filter(AuditEntry.date >= since)
        if action:
            query = query.filter(AuditEntry.action == action)
        if user_id is not None:
            query = query.filter(AuditEntry.user_id == user_id)
        if only_sensitive:
            query = query.filter(AuditEntry.action.in_(AUDIT_SENSITIVE))

        entries = query.order_by(AuditEntry.date.desc()).limit(limit).all()
        return [
            AuditRow(
                id=entry.id,
                date=entry.date,
                action=entry.action,
                action_label=AUDIT_LABELS.get(entry.action, entry.action),
                user_name=entry.user_name or "—",
                detail=entry.detail or "",
                target_type=entry.target_type or "",
                target_id=entry.target_id,
                sensitive=entry.action in AUDIT_SENSITIVE,
            )
            for entry in entries
        ]


def recent_failures(user_name: str, minutes: int, *, db=None) -> int:
    """Intentos fallidos de este usuario en los últimos `minutes`.

    Es la base del bloqueo por fuerza bruta: se cuenta contra la bitácora en
    vez de un contador en memoria, para que reiniciar la app no limpie el
    castigo.
    """
    from zyra.data.models.audit import AUDIT_LOGIN, AUDIT_LOGIN_FAILED

    since = _dt.datetime.now() - _dt.timedelta(minutes=minutes)
    with (nullcontext(db) if db is not None else session_scope()) as db:
        # Un login exitoso borra la cuenta: si el dueño entró bien, los
        # intentos previos fueron dedazos suyos, no un ataque.
        last_success = (
            db.query(AuditEntry.date)
            .filter(
                AuditEntry.action == AUDIT_LOGIN,
                AuditEntry.user_name == user_name,
                AuditEntry.date >= since,
            )
            .order_by(AuditEntry.date.desc())
            .first()
        )
        floor = max(since, last_success[0]) if last_success else since

        return (
            db.query(AuditEntry)
            .filter(
                AuditEntry.action == AUDIT_LOGIN_FAILED,
                AuditEntry.user_name == user_name,
                AuditEntry.date > floor,
            )
            .count()
        )


def purge_old(days: int = 730) -> int:
    """Borra entradas de más de `days`. Devuelve cuántas.

    Dos años por defecto. La bitácora crece poco (unas decenas de filas al
    día), así que la retención larga es barata y útil.
    """
    cutoff = _dt.datetime.now() - _dt.timedelta(days=days)
    with session_scope() as db:
        removed = (
            db.query(AuditEntry).filter(AuditEntry.date < cutoff).delete()
        )
    if removed:
        logger.info(f"Bitácora: {removed} entradas de más de {days} días eliminadas.")
    return removed
