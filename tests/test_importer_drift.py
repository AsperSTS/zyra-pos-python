"""Prueba de deriva: lo que el importador de Eleventa escribe tiene que ser EXACTAMENTE lo que Zyra espera.

El importador ya no tiene un esquema propio: crea la base con los modelos de Zyra (`sync_schema`). Estas pruebas impiden
que vuelva a separarse: cada columna que el importador inserta existe en un modelo, y la base que produce se abre en Zyra
sin que ninguna migración tenga nada pendiente.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from importlib import resources
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func

from zyra.data.base import Base
from zyra.data.migrations import schema_diff, sync_schema
from zyra.data.models.stock import MOVE_REASONS
from zyra.data.money_migration import schema_version
from zyra.migration.eleventa.direct import MigrationError, migrate

from test_eleventa_direct import _real_fdb

DIRECT = Path(__file__).resolve().parent.parent / "src" / "zyra" / "migration" / "eleventa" / "direct.py"


def _fuente() -> str:
    return DIRECT.read_text(encoding="utf-8")


def test_nadie_se_salta_el_metodo_que_se_guia_por_los_modelos():
    """El único `INSERT INTO` crudo está dentro de `_Run.insert`: el resto pasa por él y por tanto por los modelos."""
    assert len(re.findall(r"INSERT INTO", _fuente())) == 1


def test_el_importador_ya_no_trae_un_esquema_propio():
    assert not resources.files("zyra.data").joinpath("schema_v2.sql").is_file()
    assert "schema_v2" not in _fuente()
    assert "executescript" not in _fuente()


def test_las_tablas_de_auditoria_de_la_migracion_son_modelos():
    nombres = {t.name for t in Base.metadata.sorted_tables}
    assert {"migration_runs", "migration_changes", "migration_controls", "legacy_generators"} <= nombres


def _run(tmp_path):
    from zyra.migration.eleventa.direct import _Run, Report

    ruta = tmp_path / "x.db"
    sync_schema(create_engine(f"sqlite:///{ruta}"))
    con = sqlite3.connect(ruta)
    return _Run(con, Report("x.fdb", "0" * 64, 1, "11.2")), con


def test_insertar_una_columna_que_el_modelo_no_tiene_es_un_error(tmp_path):
    run, con = _run(tmp_path)
    with pytest.raises(MigrationError, match="no tiene"):
        run.insert("categories", {"name": "A", "columna_inventada": 1})
    con.close()


def test_insertar_rellena_lo_fijo_del_modelo_y_no_adivina_lo_demas(tmp_path):
    run, con = _run(tmp_path)
    venta = run.insert("sales", {"date": "2025-01-01 10:00:00", "total": 1000})
    assert con.execute("SELECT status, discount_amount, payment, cashier_name FROM sales WHERE id=?", (venta,)).fetchone() == (
        "cerrada", 0, 0, "")
    with pytest.raises(MigrationError, match="obligatoria"):
        run.insert("sales", {"date": "2025-01-01 10:00:00"})  # sin total: no se inventa
    with pytest.raises(MigrationError, match="obligatoria"):
        run.insert("sale_items", {"sale_id": venta, "quantity": 1000, "unit_price": 1000, "subtotal": 1000})  # sin list_price
    con.close()


def test_una_base_creada_como_la_crea_el_importador_no_tiene_migraciones_pendientes(tmp_path):
    ruta = tmp_path / "x.db"
    sync_schema(create_engine(f"sqlite:///{ruta}"))
    motor = create_engine(f"sqlite:///{ruta}")
    assert schema_version(motor) == 2
    diff = schema_diff(motor)
    assert not any(diff.values()), diff
    with sqlite3.connect(ruta) as con:
        assert {r[1]: r[2] for r in con.execute("PRAGMA table_info(sale_items)")}["list_price"] == "INTEGER"


# ── con el archivo real de la tienda ─────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def importada(tmp_path_factory):
    fdb = _real_fdb()
    if fdb is None:
        pytest.skip("sin PDVDATA.FDB (ZYRA_TEST_FDB)")
    destino = tmp_path_factory.mktemp("deriva") / "importada.sqlite"
    return migrate(fdb, destino), destino


def test_lo_importado_se_abre_en_zyra_sin_migraciones_pendientes(importada):
    reporte, destino = importada
    assert reporte.ok
    motor = create_engine(f"sqlite:///{destino}")
    assert schema_version(motor) == 2
    assert not any(schema_diff(motor).values())
    reporte_sync = sync_schema(motor, backup=False)
    assert not reporte_sync.changed  # abrirla en Zyra no cambia nada


def test_todo_motivo_importado_es_uno_que_zyra_acepta(importada):
    _reporte, destino = importada
    with sqlite3.connect(destino) as con:
        pares = con.execute("SELECT DISTINCT move_type, reason FROM stock_entries").fetchall()
    assert pares
    for tipo, motivo in pares:
        assert motivo in MOVE_REASONS[tipo], (tipo, motivo)


def test_zyra_lee_lo_importado_con_sus_propios_servicios(importada, tmp_path, monkeypatch):
    from zyra.config.settings import reload_settings
    from zyra.data.database import reset_db
    from zyra.data.models import Sale, SaleItem
    from zyra.data.database import session_scope

    _reporte, destino = importada
    copia = tmp_path / "zyra.db"
    shutil.copy2(destino, copia)
    monkeypatch.setenv("ZYRA_DATA_DIR", str(tmp_path))
    reload_settings()
    manager = reset_db(f"sqlite:///{copia}")
    try:
        with session_scope() as db:
            ventas = db.query(Sale).count()  # el filtro de canceladas aplica: 2,931 cerradas
            lineas = db.query(SaleItem).count()
            sin_producto = db.query(SaleItem).filter(SaleItem.product_id.is_(None)).count()
            total = db.query(func.sum(Sale.total)).scalar()
        assert (ventas, total) == (2931, 741723.25)
        assert lineas > 0 and sin_producto > 0  # los productos comunes entran sin producto
        from zyra.services import catalog_service

        with session_scope() as db:
            from zyra.data.models import Product

            assert db.query(Product).count() == 635
            inactivos = db.query(Product).filter(Product.active.is_(False)).count()
        assert len(catalog_service.list_products()) == 635 - inactivos  # el catálogo lista solo los activos; los eliminados de Eleventa quedan inactivos
        assert inactivos == 2
        assert catalog_service.promotion_candidates(min_count=3)  # lo aprendido de las ventas comunes ya se puede proponer
    finally:
        manager.dispose()


def test_quien_cobro_se_conserva_como_texto(importada):
    _reporte, destino = importada
    with sqlite3.connect(destino) as con:
        cajeros = {c for (c,) in con.execute("SELECT DISTINCT cashier_name FROM sales") if c}
    assert cajeros  # no se crean cuentas de usuario, pero no se pierde quién cobró
