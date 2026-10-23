"""Auditoría de una migración desde otro sistema (hoy, Eleventa): de dónde vino, qué se cambió y qué controles pasaron.

Son modelos normales de Zyra (no un esquema aparte): una base importada se abre en Zyra sin ninguna migración pendiente,
y estas tablas quedan dentro de ella como constancia.
"""

from __future__ import annotations

from sqlalchemy import Column, Index, Integer, String

from zyra.data.base import Base


class LegacyGenerator(Base):
    """Valor actual de cada generador (secuencia) del sistema anterior: sirve para no repetir ids que otros ya vieron."""

    __tablename__ = "legacy_generators"

    name = Column(String, primary_key=True)
    value = Column(Integer, nullable=False)
    system = Column(Integer, nullable=False, default=0)


class MigrationRun(Base):
    __tablename__ = "migration_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(String, nullable=False)
    source_name = Column(String, nullable=False)
    source_sha256 = Column(String, nullable=False)
    source_size = Column(Integer, nullable=False)
    ods = Column(String, nullable=False)
    #: 'ok' o 'con_diferencias'
    status = Column(String, nullable=False)


class MigrationChange(Base):
    """Cada normalización: lo que había y lo que quedó, con la regla que lo cambió."""

    __tablename__ = "migration_changes"
    __table_args__ = (Index("ix_migration_changes_rule", "rule"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_name = Column(String, nullable=False)
    row_ref = Column(String, nullable=False)  # id de origen
    field = Column(String, nullable=False)
    before = Column(String, nullable=True)
    after = Column(String, nullable=True)
    rule = Column(String, nullable=False)


class MigrationControl(Base):
    """Un control de conciliación: lo esperado se calcula sobre el ORIGEN y lo real sobre el DESTINO."""

    __tablename__ = "migration_controls"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    expected = Column(String, nullable=False)
    actual = Column(String, nullable=False)
    ok = Column(Integer, nullable=False)
    detail = Column(String, nullable=False, default="")
