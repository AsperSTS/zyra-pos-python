"""Conexión, sesiones y creación del esquema.

Diferencia clave con el monolito: allí `db = DatabaseManager()` corría al
importar el módulo, lo que creaba el archivo .db y sembraba datos demo con sólo
hacer `import main`. Aquí la conexión es perezosa (`get_db()`) y el sembrado es
explícito y opcional.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from zyra.config.paths import database_url
from zyra.data.base import Base
from zyra.data.models import *  # noqa: F401,F403  (registra las tablas en Base)


class DatabaseManager:
    def __init__(self, url: str | None = None, echo: bool = False):
        self.url = url or database_url()
        self.engine: Engine = create_engine(
            self.url,
            echo=echo,
            future=True,
            # SQLite + Qt: los diálogos modales pueden tocar la sesión desde
            # el mismo hilo, pero los timers del dashboard no siempre.
            connect_args={"check_same_thread": False}
            if self.url.startswith("sqlite")
            else {},
        )
        if self.url.startswith("sqlite"):
            _enable_sqlite_pragmas(self.engine)
        self.Session = sessionmaker(bind=self.engine, future=True, expire_on_commit=False)

        # `create_all` sola no basta: crea tablas que falten pero nunca
        # columnas que falten en una tabla que ya existe. Sin esto, cualquier
        # versión que agregue un campo revienta al abrir la base de la versión
        # anterior — con el historial del cliente adentro.
        from zyra.data.migrations import sync_schema

        self.schema_report = sync_schema(self.engine)

        logger.debug(f"Base de datos lista: {self.url}")

    def get_session(self) -> Session:
        return self.Session()

    @contextmanager
    def session(self, *, write: bool = False) -> Iterator[Session]:
        """Commit al salir bien, rollback al fallar, close siempre."""
        session = self.Session()
        try:
            if write and self.is_sqlite:
                # Reservar el escritor antes de leer saldos; dos operaciones
                # no deben validar simultáneamente el mismo estado antiguo.
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()

    # ── Mantenimiento ────────────────────────────────────────────────────
    # Todo esto sólo aplica a SQLite. Es lo que hace posible respaldar en
    # caliente sin arriesgar la base.

    @property
    def is_sqlite(self) -> bool:
        return self.url.startswith("sqlite")

    def file_path(self) -> Path | None:
        """Ruta del archivo .db, o None si no es SQLite ni está en memoria."""
        if not self.is_sqlite:
            return None
        raw = self.url.replace("sqlite:///", "", 1)
        if not raw or raw == ":memory:":
            return None
        return Path(raw)

    def checkpoint(self) -> None:
        """Vuelca el WAL al archivo principal.

        **Obligatorio antes de copiar el .db.** En modo WAL las escrituras
        recientes viven en `zyra.db-wal`, no en `zyra.db`. Copiar sólo el .db
        sin hacer esto produce un respaldo al que le faltan las últimas ventas
        — el error clásico de "restauré y perdí el día".
        """
        if not self.is_sqlite:
            return
        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")

    def integrity_check(self) -> tuple[bool, str]:
        """(está_sana, detalle). Se corre al restaurar, antes de aceptar nada."""
        if not self.is_sqlite:
            return True, "ok"
        with self.engine.connect() as connection:
            result = connection.exec_driver_sql("PRAGMA integrity_check").fetchone()
        detail = result[0] if result else "sin respuesta"
        return detail == "ok", detail

    def vacuum(self) -> None:
        """Compacta el archivo. Tras borrar mucho, SQLite no devuelve el espacio."""
        if not self.is_sqlite:
            return
        # VACUUM no corre dentro de una transacción; AUTOCOMMIT es obligatorio.
        with self.engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.exec_driver_sql("VACUUM")

    def analyze(self) -> None:
        """Actualiza las estadísticas que usa el planificador de consultas."""
        if not self.is_sqlite:
            return
        with self.engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.exec_driver_sql("ANALYZE")

    def backup_to(self, destination: Path) -> Path:
        """Copia consistente de la base a `destination`.

        Usa la API de respaldo en línea de SQLite, no `shutil.copy`: funciona
        **con la app abierta y vendiendo**, y garantiza que el archivo
        resultante sea un punto coherente en el tiempo. Copiar el archivo a
        mano mientras hay una transacción abierta produce un respaldo corrupto.
        """
        source_path = self.file_path()
        if source_path is None:
            raise RuntimeError("Sólo se puede respaldar una base SQLite en archivo.")

        self.checkpoint()
        destination.parent.mkdir(parents=True, exist_ok=True)

        source = sqlite3.connect(str(source_path))
        target = sqlite3.connect(str(destination))
        try:
            with target:
                source.backup(target)
        finally:
            source.close()
            target.close()
        return destination

    def table_counts(self) -> dict[str, int]:
        """Filas por tabla. Para el manifiesto del respaldo y para diagnóstico."""
        counts: dict[str, int] = {}
        with self.engine.connect() as connection:
            for table in Base.metadata.sorted_tables:
                result = connection.exec_driver_sql(
                    f"SELECT COUNT(*) FROM {table.name}"  # noqa: S608 - nombre interno
                ).fetchone()
                counts[table.name] = result[0] if result else 0
        return counts


#: PRAGMAs que se aplican a cada conexión SQLite.
#:
#: El orden importa poco, pero el razonamiento de cada uno sí:
SQLITE_PRAGMAS = (
    # WAL: los lectores no bloquean al escritor. En la caja eso significa que
    # el dashboard puede refrescar mientras se cobra una venta.
    "PRAGMA journal_mode=WAL",
    # Sin esto SQLite ignora las llaves foráneas por completo — se podría
    # borrar un producto y dejar renglones de venta apuntando a la nada.
    "PRAGMA foreign_keys=ON",
    # Confirmar dinero exige sincronizar el WAL antes de responder éxito.
    # El respaldo no sustituye la durabilidad de la transacción reciente.
    "PRAGMA synchronous=FULL",
    # 64 MB de caché de páginas (el negativo indica KB). El default son 2 MB,
    # que no alcanza para un catálogo con un año de ventas.
    "PRAGMA cache_size=-64000",
    # Índices y ordenamientos temporales en RAM, no en disco.
    "PRAGMA temp_store=MEMORY",
    # Espera a que se libere el lock en vez de fallar con "database is
    # locked" — visible al restaurar un respaldo con la app abierta.
    "PRAGMA busy_timeout=5000",
)


def _enable_sqlite_pragmas(engine: Engine) -> None:
    """Aplica `SQLITE_PRAGMAS` a cada conexión nueva."""

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection, _record):  # pragma: no cover - I/O
        cursor = dbapi_connection.cursor()
        for pragma in SQLITE_PRAGMAS:
            cursor.execute(pragma)
        cursor.close()


_db: DatabaseManager | None = None


def get_db(echo: bool = False) -> DatabaseManager:
    """Singleton perezoso. La primera llamada abre/crea la base.

    `echo=True` (desde `zyra --log-sql`) imprime cada consulta. Sólo aplica en
    la primera llamada, que es la que construye el engine.
    """
    global _db
    if _db is None:
        _db = DatabaseManager(echo=echo)
    return _db


def get_session() -> Session:
    return get_db().get_session()


@contextmanager
def session_scope(*, write: bool = False) -> Iterator[Session]:
    with get_db().session(write=write) as session:
        yield session


def reset_db(url: str | None = None) -> DatabaseManager:
    """Reemplaza el singleton. Para tests y para el importador de Eleventa."""
    global _db
    if _db is not None:
        _db.dispose()
    _db = DatabaseManager(url=url)
    from zyra.data import revision

    revision.bump()  # otra base: lo que las pantallas tengan dibujado ya no vale
    return _db
