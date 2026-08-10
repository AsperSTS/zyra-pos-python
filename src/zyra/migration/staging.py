"""Archivo intermedio entre origen y destino.

Un SQLite con una tabla por tabla del origen, más un `_meta` con el volcado del
esquema. Es inspeccionable con cualquier visor, se puede versionar, y permite
reintentar la carga sin volver a tocar Firebird.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any


class StagingDB:
    """Escribe/lee el archivo de staging."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS _meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        self.conn.commit()

    # ── Escritura ────────────────────────────────────────────────────────

    def set_meta(self, key: str, value: Any) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO _meta (key, value) VALUES (?, ?)",
            (key, json.dumps(value, ensure_ascii=False, default=str)),
        )
        self.conn.commit()

    def write_table(
        self, name: str, columns: Sequence[str], rows: Iterable[Sequence[Any]]
    ) -> int:
        """Reemplaza la tabla completa. Todo se guarda como TEXT/valor crudo:
        el staging conserva, no interpreta."""
        safe = _safe_name(name)
        column_sql = ", ".join(f'"{c}"' for c in columns)
        placeholders = ", ".join("?" for _ in columns)

        self.conn.execute(f'DROP TABLE IF EXISTS "{safe}"')
        self.conn.execute(f'CREATE TABLE "{safe}" ({column_sql})')

        count = 0
        batch: list[tuple] = []
        for row in rows:
            batch.append(tuple(_normalize(value) for value in row))
            if len(batch) >= 1000:
                self.conn.executemany(
                    f'INSERT INTO "{safe}" ({column_sql}) VALUES ({placeholders})', batch
                )
                count += len(batch)
                batch.clear()
        if batch:
            self.conn.executemany(
                f'INSERT INTO "{safe}" ({column_sql}) VALUES ({placeholders})', batch
            )
            count += len(batch)

        self.conn.commit()
        return count

    # ── Lectura ──────────────────────────────────────────────────────────

    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute(
            "SELECT value FROM _meta WHERE key = ?", (key,)
        ).fetchone()
        return json.loads(row["value"]) if row else default

    def table_names(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE '\\_%' ESCAPE '\\'"
        ).fetchall()
        return sorted(row["name"] for row in rows)

    def has_table(self, name: str) -> bool:
        return _safe_name(name) in self.table_names()

    def columns(self, table: str) -> list[str]:
        rows = self.conn.execute(f'PRAGMA table_info("{_safe_name(table)}")').fetchall()
        return [row["name"] for row in rows]

    def rows(self, table: str) -> list[sqlite3.Row]:
        return self.conn.execute(f'SELECT * FROM "{_safe_name(table)}"').fetchall()

    def row_count(self, table: str) -> int:
        return self.conn.execute(
            f'SELECT COUNT(*) AS n FROM "{_safe_name(table)}"'
        ).fetchone()["n"]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> StagingDB:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def _safe_name(name: str) -> str:
    """Nombres de Firebird vienen con espacios de relleno y a veces con comillas."""
    return name.strip().replace('"', "")


def _normalize(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8", errors="replace")
        except Exception:
            return value.hex()
    if isinstance(value, str):
        return value.rstrip()
    return value
