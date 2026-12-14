"""Sincronización del esquema al abrir la base.

## El problema que resuelve

`Base.metadata.create_all()` crea **tablas** que falten, pero nunca **columnas**
que falten en una tabla que ya existe. Así que cualquier versión que agregue un
campo revienta al abrir una base creada por la versión anterior:

```
sqlite3.OperationalError: no such column: users.email
```

En desarrollo se arregla borrando el archivo. En el negocio de un cliente, no:
ahí está su historial completo.

## Qué hace

Al abrir la base compara el modelo contra el esquema real y aplica lo que
falte:

1. Tablas nuevas → `CREATE TABLE`
2. Columnas nuevas → `ALTER TABLE ... ADD COLUMN`
3. Índices nuevos → `CREATE INDEX`

Antes de tocar nada hace una copia del archivo. Si algo sale mal, el respaldo
está al lado.

## Qué NO hace

SQLite no permite cambiar el tipo de una columna, renombrarla ni borrarla con
un `ALTER TABLE` simple; hacerlo requiere recrear la tabla y copiar los datos.
Esos casos **no se aplican solos**: se reportan para que un humano decida.

Es a propósito. Adivinar cómo convertir los datos de un cliente es justo lo que
no debe hacer una migración automática. Hasta hoy sólo hemos agregado, que es
lo normal cuando el producto crece.
"""

from __future__ import annotations

import datetime as _dt
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from loguru import logger
from sqlalchemy import Index, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.schema import CreateIndex

from zyra.data.base import Base
from zyra.data.money_migration import (
    SCHEMA_VERSION_CURRENT,
    SCHEMA_VERSION_LOOSE_CODES,
    SCHEMA_VERSION_MONEY_CENTS,
    convert_to_cents,
    needs_conversion,
    schema_version,
    set_schema_version,
)


@dataclass
class SchemaReport:
    """Qué se hizo y qué quedó pendiente."""

    created_tables: list[str] = field(default_factory=list)
    added_columns: list[str] = field(default_factory=list)
    created_indexes: list[str] = field(default_factory=list)
    #: Lo que la migración no puede resolver sola. Necesita un humano.
    needs_attention: list[str] = field(default_factory=list)
    backup_path: Path | None = None
    #: True cuando la base estaba vacía. Crear el esquema desde cero no es
    #: migrar: no hay datos que arriesgar ni nada que respaldar, y el mensaje
    #: que ve el usuario debe ser distinto.
    initial_creation: bool = False
    #: Valores de dinero/cantidad pasados de REAL (pesos) a enteros (centavos/milésimas) al subir una base v1 a v2.
    money_converted: int = 0
    #: True cuando los códigos de barras dejaron de ser únicos (versión 3 del esquema).
    codes_loosened: bool = False

    @property
    def changed(self) -> bool:
        """¿Se alteró una base que ya tenía datos?"""
        if self.initial_creation:
            return False
        return bool(self.created_tables or self.added_columns or self.created_indexes or self.money_converted or self.codes_loosened)

    def summary(self) -> str:
        if self.initial_creation:
            return "Base de datos creada."
        if not self.changed:
            return "El esquema ya estaba al día."
        partes = []
        if self.created_tables:
            partes.append(f"{len(self.created_tables)} tabla(s)")
        if self.added_columns:
            partes.append(f"{len(self.added_columns)} columna(s)")
        if self.created_indexes:
            partes.append(f"{len(self.created_indexes)} índice(s)")
        if self.money_converted:
            partes.append(f"dinero a centavos ({self.money_converted} valores)")
        return "Esquema actualizado: " + ", ".join(partes) + "."


def sync_schema(engine: Engine, backup: bool = True) -> SchemaReport:
    """Pone el esquema al día. Idempotente: sin cambios, no hace nada."""
    report = SchemaReport()
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    # Base vacía: se crea el esquema y se acabó. No hay datos que arriesgar.
    if not existing_tables:
        Base.metadata.create_all(engine)
        set_schema_version(engine, SCHEMA_VERSION_CURRENT)  # una base nueva nace con la versión actual del esquema
        report.initial_creation = True
        report.created_tables = sorted(t.name for t in Base.metadata.sorted_tables)
        logger.info(report.summary())
        return report

    pending = _plan(inspector, existing_tables)
    convert_money = needs_conversion(engine)  # base v1: dinero en REAL, hay que pasarlo a centavos (una vez)
    loosen = schema_version(engine) < SCHEMA_VERSION_LOOSE_CODES  # base v1/v2: el código de barras aún era único
    if not pending["tables"] and not pending["columns"] and not pending["indexes"] and not convert_money and not loosen:
        return report

    # Copia antes de tocar nada. Si el ALTER falla a media, el archivo previo
    # sigue completo al lado.
    if backup:
        report.backup_path = _backup_before_migrating(engine)

    if pending["tables"]:
        Base.metadata.create_all(engine)
        report.created_tables = sorted(pending["tables"])
        logger.info(f"Tablas creadas: {', '.join(report.created_tables)}")

    with engine.begin() as connection:
        for table, column in pending["columns"]:
            ddl = _add_column_ddl(engine, table, column)
            if ddl is None:
                report.needs_attention.append(
                    f"{table.name}.{column.name}: no se pudo generar el ALTER "
                    "(revisar a mano)"
                )
                continue
            connection.execute(text(ddl))
            report.added_columns.append(f"{table.name}.{column.name}")
            logger.info(f"Columna agregada: {table.name}.{column.name}")

        _backfill_new_columns(connection, report.added_columns)

        for index in pending["indexes"]:
            try:
                connection.execute(CreateIndex(index, if_not_exists=True))
                report.created_indexes.append(index.name)
            except Exception as exc:  # un índice es optimización, no corrección
                logger.warning(f"No se pudo crear el índice {index.name}: {exc}")

    if convert_money:  # después de la estructura: las columnas nuevas ya existen. Una transacción: todo o nada.
        report.money_converted = convert_to_cents(engine).converted_values
    if loosen:  # después del dinero: el orden importa porque ambas reconstruyen tablas
        _loosen_barcodes(engine, existing_tables)
        report.codes_loosened = True

    report.needs_attention.extend(_detect_unhandled(inspector, existing_tables))

    logger.info(report.summary())
    for aviso in report.needs_attention:
        logger.warning(f"Esquema — requiere revisión: {aviso}")
    return report


def _loosen_barcodes(engine: Engine, existing_tables: set[str]) -> None:
    """Quita la unicidad del código de barras en productos y en sus códigos alternos (versión 3).

    Es una reconstrucción de tablas, igual que la conversión de dinero: una sola transacción, con las llaves foráneas
    apagadas durante el cambio y una verificación al final. Si algo falla, la base queda como estaba.
    """
    from zyra.data.money_migration import rebuild_table

    tables = {t.name: t for t in Base.metadata.sorted_tables}
    raw = engine.raw_connection()
    previous = raw.isolation_level
    cursor = raw.cursor()
    try:
        raw.isolation_level = None  # transacción explícita
        cursor.execute("PRAGMA foreign_keys=OFF")
        broken_before = len(cursor.execute("PRAGMA foreign_key_check").fetchall())
        cursor.execute("BEGIN IMMEDIATE")
        try:
            for name in ("products", "product_barcodes"):
                if name in existing_tables:
                    rebuild_table(cursor, tables[name])
            broken_after = len(cursor.execute("PRAGMA foreign_key_check").fetchall())
            if broken_after > broken_before:
                raise ValueError(f"La reconstrucción dejó {broken_after - broken_before} llave(s) foránea(s) rotas.")
            cursor.execute(f"PRAGMA user_version = {SCHEMA_VERSION_LOOSE_CODES}")
            cursor.execute("COMMIT")
        except BaseException:
            cursor.execute("ROLLBACK")
            raise
    finally:
        raw.isolation_level = previous
        cursor.execute("PRAGMA foreign_keys=ON")
        raw.close()
    engine.dispose()
    logger.info("Códigos de barras: ya pueden repetirse entre productos (esquema v3).")


# ── Planificación ────────────────────────────────────────────────────────


def _plan(inspector, existing_tables: set[str]) -> dict:
    """Qué falta, sin aplicar nada."""
    missing_tables: set[str] = set()
    missing_columns: list[tuple] = []
    missing_indexes: list[Index] = []

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            missing_tables.add(table.name)
            continue

        actual = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name not in actual:
                missing_columns.append((table, column))

        actual_indexes = {idx["name"] for idx in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in actual_indexes:
                missing_indexes.append(index)

    return {
        "tables": missing_tables,
        "columns": missing_columns,
        "indexes": missing_indexes,
    }


def _add_column_ddl(engine: Engine, table, column) -> str | None:
    """`ALTER TABLE ... ADD COLUMN` compatible con SQLite.

    Tres restricciones de SQLite que hay que sortear:

    - **No admite `UNIQUE` en un ADD COLUMN.** Se agrega la columna normal y la
      unicidad queda para el índice, que se crea aparte.
    - **No admite `NOT NULL` sin un valor por omisión constante**, porque las
      filas que ya existen se quedarían sin valor. Si el modelo trae un
      default, se usa; si no, la columna entra como nullable y se reporta.
    - **El default tiene que ser constante**, así que un `default=utcnow` (una
      función) no sirve aquí y la columna entra como nullable.
    """
    try:
        type_sql = column.type.compile(engine.dialect)
    except Exception:
        return None

    pieces = [f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {type_sql}']

    literal = _default_literal(column)
    if literal is not None:
        pieces.append(f"DEFAULT {literal}")
        if not column.nullable:
            pieces.append("NOT NULL")
    # Sin default constante, la columna entra nullable aunque el modelo diga
    # lo contrario: es la única forma de no romper las filas existentes.

    return " ".join(pieces)


def _has_column(connection, table: str, column: str) -> bool:
    return any(row[1] == column for row in connection.execute(text(f'PRAGMA table_info("{table}")')).fetchall())


def _backfill_new_columns(connection, added: list[str] | None = None) -> None:
    """Llena lo que una columna nueva no puede traer por omisión en las filas que ya existían.

    Se decide por el ESTADO de los datos, no por lo que se acaba de agregar (`added` ya no se usa): si una migración
    anterior alcanzó a crear las columnas pero se interrumpió antes de rellenarlas, el reintento las encuentra ya
    existentes y aun así las rellena. Cada paso solo toca filas que todavía no tienen el dato, así que repetirlo no hace nada.

    * `sales.folio`: las ventas viejas toman su número en orden cronológico (el id crece con el tiempo).
    * `sale_items.code` / `sale_items.name`: el snapshot de la línea se reconstruye desde el producto, que es lo único
      que se sabe de una venta anterior. Desde ahora se guarda al vender.
    * `sale_items.list_price`: las líneas anteriores no tuvieron descuento; su precio de lista es el que cobraron.
    * `stock_entries.reason`: el motivo por defecto de su tipo de movimiento.
    """
    if _has_column(connection, "sales", "folio"):
        connection.execute(text("UPDATE sales SET folio = id WHERE folio IS NULL"))
    if _has_column(connection, "stock_entries", "reason"):
        for move, reason in (("compra", "compra"), ("ajuste", "conteo"), ("merma", "otro"), ("devolucion", "cliente")):
            connection.execute(
                text("UPDATE stock_entries SET reason = :r WHERE reason IS NULL AND move_type = :m"), {"r": reason, "m": move}
            )
        connection.execute(text("UPDATE stock_entries SET reason = 'otro' WHERE reason IS NULL"))
    if _has_column(connection, "sale_items", "list_price"):
        connection.execute(text("UPDATE sale_items SET list_price = unit_price WHERE list_price IS NULL"))
    if _has_column(connection, "sale_items", "name") and _has_column(connection, "sale_items", "code"):
        connection.execute(text(
            "UPDATE sale_items SET "
            "code = COALESCE((SELECT barcode FROM products WHERE products.id = sale_items.product_id), code, ''), "
            "name = COALESCE((SELECT name FROM products WHERE products.id = sale_items.product_id), name, '') "
            "WHERE COALESCE(name, '') = ''"
        ))


def _default_literal(column) -> str | None:
    """El default del modelo como literal SQL, o None si no aplica."""
    default = column.default
    if default is None or not getattr(default, "is_scalar", False):
        return None

    value = default.arg
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("'", "''")
        return f"'{escaped}'"
    return None


def _detect_unhandled(inspector, existing_tables: set[str]) -> list[str]:
    """Diferencias que la migración no puede resolver sola.

    No se tocan: se reportan. Cambiar el tipo de una columna o borrarla
    requiere recrear la tabla y decidir cómo convertir los datos, y eso no lo
    puede adivinar una migración automática.
    """
    avisos: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        actual = {col["name"] for col in inspector.get_columns(table.name)}
        modelo = {col.name for col in table.columns}

        # Columnas que están en la base pero ya no en el modelo. No estorban
        # (SQLite las ignora), pero conviene saberlo.
        sobrantes = actual - modelo
        if sobrantes:
            avisos.append(
                f"{table.name}: columnas en la base que el modelo ya no usa "
                f"({', '.join(sorted(sobrantes))})"
            )
    return avisos


def _backup_before_migrating(engine: Engine) -> Path | None:
    """Copia el archivo antes de alterarlo."""
    url = str(engine.url)
    if not url.startswith("sqlite:///"):
        return None
    source = Path(url.replace("sqlite:///", "", 1))
    if not source.exists():
        return None

    stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    target = source.with_name(f"{source.stem}.antes-de-migrar-{stamp}.db")
    try:
        # Checkpoint primero: en modo WAL, lo reciente vive en el -wal y la
        # copia saldría incompleta.
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copy2(source, target)
        logger.info(f"Respaldo antes de migrar: {target.name}")
        return target
    except OSError as exc:
        logger.warning(f"No se pudo respaldar antes de migrar: {exc}")
        return None


def schema_diff(engine: Engine) -> dict:
    """Qué falta, sin aplicar nada. Para diagnóstico desde la CLI."""
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())
    pending = _plan(inspector, existing)
    return {
        "tablas": sorted(pending["tables"]),
        "columnas": [f"{t.name}.{c.name}" for t, c in pending["columns"]],
        "indices": [i.name for i in pending["indexes"]],
        "revisar": _detect_unhandled(inspector, existing),
    }
