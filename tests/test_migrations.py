"""Sincronización del esquema al abrir una base vieja.

El escenario que protegen: un cliente lleva un año usando Zyra, se actualiza la
app, y la versión nueva agregó columnas. Si esto falla, la app no abre y el
historial del negocio queda inaccesible.

Las pruebas construyen bases con esquemas *viejos* a mano —no con
`create_all`— porque eso es exactamente lo que hay en la computadora del
cliente.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from zyra.data.migrations import schema_diff, sync_schema


def _old_database(path, tables: dict[str, str]) -> None:
    """Crea una base con el esquema de una versión anterior."""
    con = sqlite3.connect(path)
    for ddl in tables.values():
        con.execute(ddl)
    con.commit()
    con.close()


@pytest.fixture()
def old_db(tmp_path):
    """Base como la de un cliente: `users` y `loans` sin los campos nuevos."""
    path = tmp_path / "vieja.db"
    _old_database(
        path,
        {
            "users": """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR NOT NULL UNIQUE,
                    role VARCHAR NOT NULL,
                    pin_hash VARCHAR NOT NULL,
                    pin_salt VARCHAR NOT NULL,
                    active BOOLEAN,
                    created_at DATETIME,
                    last_login DATETIME
                )""",
            "loans": """
                CREATE TABLE loans (
                    id INTEGER PRIMARY KEY,
                    customer_id INTEGER,
                    customer_name VARCHAR NOT NULL,
                    phone VARCHAR,
                    amount FLOAT NOT NULL,
                    amount_paid FLOAT,
                    date_issued DATETIME,
                    date_paid DATETIME,
                    is_paid BOOLEAN,
                    notes VARCHAR,
                    sale_id INTEGER,
                    external_id VARCHAR
                )""",
        },
    )
    con = sqlite3.connect(path)
    con.execute(
        "INSERT INTO users (name, role, pin_hash, pin_salt, active) "
        "VALUES ('ADMIN', 'admin', 'hash', 'salt', 1)"
    )
    con.execute(
        "INSERT INTO loans (customer_name, amount, amount_paid, is_paid) "
        "VALUES ('DOÑA MARY', 150.0, 50.0, 0)"
    )
    con.commit()
    con.close()
    return path


def test_detecta_las_columnas_que_faltan(old_db):
    engine = create_engine(f"sqlite:///{old_db}")

    diferencias = schema_diff(engine)

    assert "users.email" in diferencias["columnas"]
    assert "loans.term_type" in diferencias["columnas"]
    # Las tablas nuevas también.
    assert "cash_sessions" in diferencias["tablas"]


def test_agrega_las_columnas_que_faltan(old_db):
    engine = create_engine(f"sqlite:///{old_db}")

    reporte = sync_schema(engine, backup=False)

    assert reporte.changed
    assert "users.email" in reporte.added_columns
    assert schema_diff(engine)["columnas"] == []


def test_no_pierde_datos(old_db):
    """Lo único que de verdad importa."""
    engine = create_engine(f"sqlite:///{old_db}")

    sync_schema(engine, backup=False)

    con = sqlite3.connect(old_db)
    usuarios = con.execute("SELECT name, role FROM users").fetchall()
    fiados = con.execute("SELECT customer_name, amount FROM loans").fetchall()
    con.close()

    assert usuarios == [("ADMIN", "admin")]
    # Una base v1 guardaba pesos en REAL; al subir a v2 el dinero pasa a centavos enteros: $150.00 = 15000.
    assert fiados == [("DOÑA MARY", 15000)]


def test_las_columnas_nuevas_toman_su_valor_por_omision(old_db):
    """Un fiado viejo tiene que quedar como plazo flexible, no en NULL."""
    engine = create_engine(f"sqlite:///{old_db}")

    sync_schema(engine, backup=False)

    con = sqlite3.connect(old_db)
    term_type = con.execute("SELECT term_type FROM loans").fetchone()[0]
    con.close()

    assert term_type == "flexible"


def test_la_app_puede_leer_la_base_migrada(old_db):
    """La prueba de fuego: que el ORM funcione después de migrar."""
    from zyra.data.database import reset_db
    from zyra.services import auth_service, loans_service

    reset_db(f"sqlite:///{old_db}")

    # Antes de la migración esto reventaba con "no such column: users.email".
    assert auth_service.ensure_default_admin() is False  # ya había un admin
    pendientes = loans_service.list_pending()
    assert len(pendientes) == 1
    assert pendientes[0].customer_name == "DOÑA MARY"
    assert not pendientes[0].is_fixed_term


def test_es_idempotente(old_db):
    """Abrir la app dos veces no debe intentar migrar dos veces."""
    engine = create_engine(f"sqlite:///{old_db}")
    sync_schema(engine, backup=False)

    segunda = sync_schema(engine, backup=False)

    assert not segunda.changed
    assert segunda.summary() == "El esquema ya estaba al día."


def test_una_base_nueva_se_crea_no_se_migra(tmp_path):
    """Crear el esquema desde cero no es migrar: no hay datos que arriesgar."""
    engine = create_engine(f"sqlite:///{tmp_path / 'nueva.db'}")

    reporte = sync_schema(engine, backup=False)

    assert reporte.initial_creation
    assert not reporte.changed
    assert reporte.summary() == "Base de datos creada."
    assert schema_diff(engine)["columnas"] == []


def test_respalda_antes_de_migrar(old_db):
    """Si el ALTER falla a media, el archivo previo sigue completo al lado."""
    engine = create_engine(f"sqlite:///{old_db}")

    reporte = sync_schema(engine, backup=True)

    assert reporte.backup_path is not None
    assert reporte.backup_path.exists()
    assert "antes-de-migrar" in reporte.backup_path.name


def test_no_respalda_si_no_hay_nada_que_migrar(tmp_path):
    """Abrir la app a diario no debe llenar el disco de copias."""
    engine = create_engine(f"sqlite:///{tmp_path / 'nueva.db'}")
    sync_schema(engine, backup=True)

    segunda = sync_schema(engine, backup=True)

    assert segunda.backup_path is None


def test_reporta_columnas_que_el_modelo_ya_no_usa(tmp_path):
    """No se borran solas: borrar datos de un cliente no se adivina."""
    path = tmp_path / "conextra.db"
    _old_database(
        path,
        {
            "users": """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR NOT NULL UNIQUE,
                    role VARCHAR NOT NULL,
                    pin_hash VARCHAR NOT NULL,
                    pin_salt VARCHAR NOT NULL,
                    campo_que_ya_no_existe VARCHAR
                )"""
        },
    )
    engine = create_engine(f"sqlite:///{path}")

    reporte = sync_schema(engine, backup=False)

    assert any("campo_que_ya_no_existe" in aviso for aviso in reporte.needs_attention)
    # Y sigue ahí: se reporta, no se toca.
    con = sqlite3.connect(path)
    columnas = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    con.close()
    assert "campo_que_ya_no_existe" in columnas


def test_agrega_los_indices_que_faltan(old_db):
    engine = create_engine(f"sqlite:///{old_db}")

    reporte = sync_schema(engine, backup=False)

    assert reporte.created_indexes
    assert schema_diff(engine)["indices"] == []
