"""Lectura de la base Firebird de Eleventa.

El punto delicado de toda la migración: **la versión de ODS del archivo tiene
que coincidir con la del motor Firebird instalado**. Un `PDVDATA.FDB` de
Eleventa es ODS 11.x (Firebird 2.x); un cliente Firebird 3, 4 o 5 lo rechaza
con "unsupported on-disk structure". `inspect_file()` lee el encabezado sin
motor alguno para diagnosticar eso antes de intentar conectar.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

#: ODS mayor -> versiones de Firebird que la pueden abrir.
ODS_TO_FIREBIRD = {
    10: "Firebird 1.0 – 1.5",
    11: "Firebird 2.0 – 2.5",
    12: "Firebird 3.0",
    13: "Firebird 4.0 – 5.0",
}

#: Motor recomendado por ODS mayor, para el mensaje de diagnóstico.
ODS_ENGINE_HINT = {
    10: "Firebird 1.5",
    11: "Firebird 2.5",
    12: "Firebird 3.0",
    13: "Firebird 5.0",
}


class FirebirdUnavailable(RuntimeError):
    """No hay un motor Firebird utilizable para este archivo."""


@dataclass(frozen=True)
class FdbInfo:
    """Lo que se puede saber del archivo sin abrir Firebird."""

    path: Path
    size_bytes: int
    page_size: int
    ods_major: int
    ods_minor: int
    is_firebird: bool

    @property
    def ods(self) -> str:
        return f"{self.ods_major}.{self.ods_minor}"

    @property
    def engine_range(self) -> str:
        return ODS_TO_FIREBIRD.get(self.ods_major, "desconocida")

    @property
    def recommended_engine(self) -> str:
        return ODS_ENGINE_HINT.get(self.ods_major, "desconocido")

    def describe(self) -> str:
        return (
            f"{self.path.name}: {self.size_bytes / 1_048_576:.1f} MB, "
            f"página {self.page_size} bytes, ODS {self.ods} "
            f"→ se abre con {self.engine_range}."
        )


def inspect_file(path: str | Path) -> FdbInfo:
    """Lee la página de encabezado del .FDB. No necesita Firebird instalado."""
    path = Path(path)
    with path.open("rb") as handle:
        header = handle.read(72)

    if len(header) < 72 or header[0] != 1:
        raise ValueError(f"{path} no parece una base de datos Firebird/InterBase.")

    page_size = struct.unpack("<H", header[16:18])[0]
    raw_ods = struct.unpack("<H", header[18:20])[0]
    ods_minor = struct.unpack("<H", header[62:64])[0]

    return FdbInfo(
        path=path,
        size_bytes=path.stat().st_size,
        page_size=page_size,
        ods_major=raw_ods & 0x7FF,
        ods_minor=ods_minor,
        is_firebird=bool(raw_ods & 0x8000),
    )


# Sólo tablas de usuario: las RDB$/MON$ son del sistema.
_USER_TABLES_SQL = """
    SELECT TRIM(RDB$RELATION_NAME)
    FROM RDB$RELATIONS
    WHERE RDB$VIEW_BLR IS NULL
      AND (RDB$SYSTEM_FLAG IS NULL OR RDB$SYSTEM_FLAG = 0)
    ORDER BY 1
"""

_COLUMNS_SQL = """
    SELECT TRIM(rf.RDB$FIELD_NAME),
           f.RDB$FIELD_TYPE,
           f.RDB$FIELD_LENGTH,
           f.RDB$FIELD_SCALE,
           rf.RDB$NULL_FLAG
    FROM RDB$RELATION_FIELDS rf
    JOIN RDB$FIELDS f ON f.RDB$FIELD_NAME = rf.RDB$FIELD_SOURCE
    WHERE rf.RDB$RELATION_NAME = ?
    ORDER BY rf.RDB$FIELD_POSITION
"""


class FirebirdSource:
    """Conexión de sólo lectura a la base de Eleventa.

    Prueba `firebird-driver` (moderno) y si no está, `fdb` (legado). Ambos
    necesitan una `fbclient` cuyo motor soporte la ODS del archivo.
    """

    def __init__(
        self,
        dsn: str,
        user: str = "SYSDBA",
        password: str = "masterkey",
        charset: str = "WIN1252",
    ):
        self.dsn = dsn
        self.user = user
        self.password = password
        # Eleventa es software mexicano sobre Windows: los acentos vienen en
        # WIN1252, no en UTF-8. Con el charset equivocado salen "Az�car".
        self.charset = charset
        self._connection = None
        self.driver_name = ""

    def connect(self):
        last_error: Exception | None = None

        try:
            import firebird.driver as fbdriver

            self._connection = fbdriver.connect(
                self.dsn,
                user=self.user,
                password=self.password,
                charset=self.charset,
            )
            self.driver_name = "firebird-driver"
            return self._connection
        except ImportError as exc:
            last_error = exc
        except Exception as exc:
            last_error = exc

        try:
            import fdb

            self._connection = fdb.connect(
                dsn=self.dsn,
                user=self.user,
                password=self.password,
                charset=self.charset,
            )
            self.driver_name = "fdb"
            return self._connection
        except ImportError:
            pass
        except Exception as exc:
            last_error = exc

        raise FirebirdUnavailable(
            "No se pudo conectar a Firebird.\n"
            f"  DSN: {self.dsn}\n"
            f"  Último error: {last_error}\n\n"
            "Causas típicas:\n"
            "  • No hay driver:  pip install firebird-driver\n"
            "  • No hay fbclient: instala el cliente Firebird de la versión correcta.\n"
            "  • 'unsupported on-disk structure': el motor instalado es más nuevo\n"
            "    que el archivo. Un .FDB de Eleventa (ODS 11) necesita Firebird 2.5.\n"
            "    Ver docs/MIGRACION_ELEVENTA.md para las tres formas de resolverlo."
        )

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def __enter__(self) -> FirebirdSource:
        self.connect()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ── Introspección ────────────────────────────────────────────────────

    def list_tables(self) -> list[str]:
        cursor = self._connection.cursor()
        cursor.execute(_USER_TABLES_SQL)
        return [row[0].strip() for row in cursor.fetchall()]

    def describe_table(self, table: str) -> list[dict]:
        cursor = self._connection.cursor()
        cursor.execute(_COLUMNS_SQL, (table,))
        return [
            {
                "name": row[0].strip(),
                "type": _FIELD_TYPES.get(row[1], str(row[1])),
                "length": row[2],
                "scale": row[3],
                "not_null": bool(row[4]),
            }
            for row in cursor.fetchall()
        ]

    def read_table(self, table: str) -> tuple[list[str], list[tuple]]:
        cursor = self._connection.cursor()
        cursor.execute(f'SELECT * FROM "{table}"')
        columns = [d[0].strip() for d in cursor.description]
        return columns, cursor.fetchall()

    def row_count(self, table: str) -> int:
        cursor = self._connection.cursor()
        cursor.execute(f'SELECT COUNT(*) FROM "{table}"')
        return cursor.fetchone()[0]


_FIELD_TYPES = {
    7: "SMALLINT",
    8: "INTEGER",
    10: "FLOAT",
    12: "DATE",
    13: "TIME",
    14: "CHAR",
    16: "BIGINT",
    27: "DOUBLE",
    35: "TIMESTAMP",
    37: "VARCHAR",
    261: "BLOB",
}
