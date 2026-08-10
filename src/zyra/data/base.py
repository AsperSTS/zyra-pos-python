"""Base declarativa compartida por todos los modelos."""

from __future__ import annotations

import datetime as _dt

from sqlalchemy.orm import declarative_base

Base = declarative_base()


def utcnow() -> _dt.datetime:
    """Timestamp por defecto. Hora local: el POS es de un solo local."""
    return _dt.datetime.now()
