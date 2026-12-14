"""Conversión de una base de Zyra v1 (dinero y cantidades en `REAL`) a v2 (centavos y milésimas enteros).

Es el caso que `sync_schema` deliberadamente NO resuelve solo ("adivinar cómo convertir los datos de un cliente es justo lo
que no debe hacer una migración automática"). Aquí no se adivina: la conversión es **explícita, versionada y reversible**.

* La versión del esquema vive en `PRAGMA user_version`: **2** = dinero en centavos. Una base nueva nace en 2.
* Una base con tablas y versión 0 es v1. Se convierte UNA vez, dentro de una transacción, y sólo después de que
  `sync_schema` haya hecho su respaldo previo. Si falla, la transacción se deshace y el archivo queda como estaba.
* La conversión se hace en Python con `Decimal` (`zyra.core.money`), no con el `ROUND` de SQLite: 12.35 pesos son 1235
  centavos aunque `12.35 * 100` valga 1235.0000000000002 en coma flotante.
* Qué columnas se convierten sale de los propios modelos (todo lo que sea `Money` o `Quantity`): no hay una lista aparte
  que se pueda desactualizar.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from zyra.core.money import to_cents, to_milli
from zyra.data.base import Base
from zyra.data.types import Money, Quantity

#: Versión del esquema en la que el dinero está en centavos y las cantidades en milésimas.
SCHEMA_VERSION_MONEY_CENTS = 2
#: Versión 3: el código de barras de un producto ya no es único. Varios productos pueden compartir código (por ejemplo, el mismo
#: código en dos categorías distintas) y en la caja se elige cuál es.
SCHEMA_VERSION_LOOSE_CODES = 3
SCHEMA_VERSION_CURRENT = SCHEMA_VERSION_LOOSE_CODES


@dataclass
class MoneyConversionReport:
    converted_values: int = 0
    tables: dict[str, int] = field(default_factory=dict)
    skipped_non_numeric: list[str] = field(default_factory=list)
    rebuilt_tables: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"Dinero a centavos: {self.converted_values} valores en {len(self.tables)} tabla(s); "
            f"{len(self.rebuilt_tables)} tabla(s) reconstruida(s) con columnas enteras."
        )


def schema_version(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(text("PRAGMA user_version")).scalar() or 0)


def set_schema_version(engine: Engine, version: int) -> None:
    # PRAGMA no admite parámetros; `version` es un entero nuestro, nunca texto del usuario.
    with engine.begin() as connection:
        connection.execute(text(f"PRAGMA user_version = {int(version)}"))


def exact_columns() -> list[tuple[str, str, object]]:
    """(tabla, columna, conversión) de todas las columnas Money y Quantity de los modelos."""
    out = []
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if isinstance(column.type, Money):
                out.append((table.name, column.name, to_cents))
            elif isinstance(column.type, Quantity):
                out.append((table.name, column.name, to_milli))
    return out


def needs_conversion(engine: Engine) -> bool:
    """¿Tiene datos de una versión anterior sin convertir? (hay tablas, pero la versión es menor a 2)."""
    return bool(inspect(engine).get_table_names()) and schema_version(engine) < SCHEMA_VERSION_MONEY_CENTS


def _declared_types(cursor, table: str) -> dict[str, str]:
    return {row[1]: (row[2] or "").upper() for row in cursor.execute(f'PRAGMA table_info("{table}")').fetchall()}


def _rebuild_with_integer_columns(cursor, table, report: "MoneyConversionReport") -> None:
    """Reconstruye una tabla con sus columnas de dinero/cantidad declaradas INTEGER (ver `rebuild_table`)."""
    rebuild_table(cursor, table)
    report.rebuilt_tables.append(table.name)


def rebuild_table(cursor, table) -> None:
    """Reconstruye una tabla con el esquema actual de su modelo (receta oficial de SQLite).

    Se usa cuando SQLite no puede hacer el cambio con un ALTER: cambiar el tipo de una columna (una base v1 declara el
    dinero como FLOAT) o quitar una restricción (un código de barras que ya no es único). Se crea la tabla nueva con el
    esquema del modelo, se copian las filas, se borra la vieja, se renombra y se recrean los índices. Quien la llama debe
    tener `PRAGMA foreign_keys` apagado y estar dentro de una transacción.
    """
    from sqlalchemy.schema import CreateIndex, CreateTable
    from sqlalchemy.dialects import sqlite

    old_columns = set(_declared_types(cursor, table.name))
    columns = [c.name for c in table.columns if c.name in old_columns]
    temp = f"{table.name}__nueva"
    ddl = str(CreateTable(table).compile(dialect=sqlite.dialect()))
    head = f"CREATE TABLE {table.name} ("
    quoted = f'CREATE TABLE "{table.name}" ('
    if head in ddl:
        ddl = ddl.replace(head, f'CREATE TABLE "{temp}" (', 1)
    elif quoted in ddl:
        ddl = ddl.replace(quoted, f'CREATE TABLE "{temp}" (', 1)
    else:  # no se reconoce el DDL: mejor abortar que adivinar
        raise ValueError(f"No se pudo preparar la reconstrucción de {table.name}.")
    cursor.execute(ddl)
    listed = ", ".join(f'"{c}"' for c in columns)
    cursor.execute(f'INSERT INTO "{temp}" ({listed}) SELECT {listed} FROM "{table.name}"')
    copied = cursor.execute(f'SELECT COUNT(*) FROM "{temp}"').fetchone()[0]
    original = cursor.execute(f'SELECT COUNT(*) FROM "{table.name}"').fetchone()[0]
    if copied != original:
        raise ValueError(f"{table.name}: se copiaron {copied} filas de {original}.")
    cursor.execute(f'DROP TABLE "{table.name}"')
    cursor.execute(f'ALTER TABLE "{temp}" RENAME TO "{table.name}"')
    for index in table.indexes:
        cursor.execute(str(CreateIndex(index, if_not_exists=True).compile(dialect=sqlite.dialect())))


def convert_to_cents(engine: Engine) -> MoneyConversionReport:
    """Convierte pesos/unidades `REAL` a centavos/milésimas enteros, en una sola transacción, y marca la versión 2.

    1. Convierte cada valor en Python con `Decimal` (un valor que no es número finito aborta TODO: no se inventa un dato).
    2. Reconstruye las tablas con las columnas declaradas `INTEGER` (las de v1 son `FLOAT` y guardarían 1235.0).
    3. Verifica antes de confirmar: mismas filas, ningún valor de dinero que no sea entero, sin llaves foráneas rotas nuevas.
    4. Marca la versión 2.

    Todo en UNA transacción: si cualquier paso falla se deshace completo y el archivo queda como estaba. Idempotente por
    versión: si ya es 2 no hace nada.
    """
    report = MoneyConversionReport()
    if schema_version(engine) >= SCHEMA_VERSION_MONEY_CENTS:
        return report
    tables = {t.name: t for t in Base.metadata.sorted_tables}
    raw = engine.raw_connection()
    previous_isolation = raw.isolation_level
    try:
        raw.isolation_level = None  # transacción explícita: así el DDL de la reconstrucción entra en ella
        cursor = raw.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")  # la receta de SQLite lo exige; se revisa con foreign_key_check
        existing = {row[0] for row in cursor.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        broken_before = len(cursor.execute("PRAGMA foreign_key_check").fetchall())
        cursor.execute("BEGIN IMMEDIATE")
        try:
            for table, column, convert in exact_columns():
                if table not in existing or column not in _declared_types(cursor, table):
                    continue
                rows = cursor.execute(f'SELECT rowid, "{column}" FROM "{table}" WHERE "{column}" IS NOT NULL').fetchall()
                updates = []
                for rowid, value in rows:
                    if isinstance(value, (bytes, str)):
                        raise ValueError(f"{table}.{column} (fila {rowid}): {value!r} no es un número")
                    updates.append((convert(value), rowid))
                if updates:
                    cursor.executemany(f'UPDATE "{table}" SET "{column}" = ? WHERE rowid = ?', updates)
                    report.converted_values += len(updates)
                    report.tables[table] = report.tables.get(table, 0) + len(updates)

            money_tables = {t for t, _c, _f in exact_columns()}
            for name in sorted(money_tables & existing):
                declared = _declared_types(cursor, name)
                wanted = {c for t, c, _f in exact_columns() if t == name}
                if any(declared.get(c, "INTEGER") != "INTEGER" for c in wanted):
                    _rebuild_with_integer_columns(cursor, tables[name], report)

            for table, column, _convert in exact_columns():
                if table not in existing:
                    continue
                loose = cursor.execute(
                    f'SELECT COUNT(*) FROM "{table}" WHERE typeof("{column}") NOT IN (\'integer\', \'null\')'
                ).fetchone()[0]
                if loose:
                    raise ValueError(f"{table}.{column}: {loose} valor(es) quedaron sin convertir a entero.")
            broken_after = len(cursor.execute("PRAGMA foreign_key_check").fetchall())
            if broken_after > broken_before:
                raise ValueError(f"La reconstrucción dejó {broken_after - broken_before} llave(s) foránea(s) rotas.")
            cursor.execute(f"PRAGMA user_version = {SCHEMA_VERSION_MONEY_CENTS}")
            cursor.execute("COMMIT")
        except BaseException:
            cursor.execute("ROLLBACK")
            raise
    finally:
        raw.isolation_level = previous_isolation
        try:
            raw.cursor().execute("PRAGMA foreign_keys=ON")
        finally:
            raw.close()
    engine.dispose()  # las conexiones del pool conocen el esquema anterior
    logger.info(report.summary())
    return report
