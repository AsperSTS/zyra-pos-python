"""Contador de cambios en los datos.

Cada escritura a la base lo incrementa. Una pantalla que solo depende de los datos guarda el número con el que se dibujó y,
al volver a entrar, se salta el recálculo si sigue siendo el mismo: antes, ir a Inventario, a Caja y regresar volvía a
consultar y a reconstruir todo exactamente igual, cada vez.

No detecta cambios hechos por OTRO programa sobre el mismo archivo (Zyra es de un solo equipo). Los escritores directos que
no pasan por la sesión (importación, restaurar un respaldo) llaman a `bump()` ellos mismos.
"""

from __future__ import annotations

from sqlalchemy import event
from sqlalchemy.orm import Session

_revision = 0


def current() -> int:
    return _revision


def bump() -> int:
    global _revision
    _revision += 1
    return _revision


@event.listens_for(Session, "after_flush")
def _on_flush(_session, _context) -> None:  # noqa: ANN001 - firma de SQLAlchemy
    bump()


@event.listens_for(Session, "after_bulk_update")
def _on_bulk_update(_update_context) -> None:  # noqa: ANN001
    bump()


@event.listens_for(Session, "after_bulk_delete")
def _on_bulk_delete(_delete_context) -> None:  # noqa: ANN001
    bump()
