"""Migración: staging, resolución de perfil y carga idempotente."""

from __future__ import annotations

from zyra.migration.eleventa.importer import load_from_staging
from zyra.migration.eleventa.mapping import build_profile
from zyra.migration.eleventa.source import inspect_file
from zyra.migration.staging import StagingDB
from zyra.services import catalog_service, loans_service


def _fake_eleventa(path) -> str:
    """Staging con nombres al estilo Eleventa, para probar el resolvedor."""
    staging = StagingDB(path)
    staging.write_table(
        "DEPARTAMENTOS", ["ID", "NOMBRE"], [(1, "Bebidas"), (2, "Dulces")]
    )
    staging.write_table(
        "PRODUCTOS",
        ["ID", "CODIGO", "DESCRIPCION", "COSTO", "PRECIO", "EXISTENCIA", "MINIMO", "IDDEPARTAMENTO", "ACTIVO"],
        [
            (1, "7501", "Coca Cola 600", 12.0, 22.0, 40, 10, 1, "S"),
            (2, "7502", "Paleta Payaso", 5.0, 12.0, 3, 8, 2, "S"),
            (3, "7503", "Producto viejo", 1.0, 2.0, 0, 0, 2, "N"),
        ],
    )
    staging.write_table(
        "CLIENTES", ["ID", "NOMBRE", "TELEFONO"], [(7, "Doña Mary", "5511223344")]
    )
    staging.write_table(
        "VENTAS",
        ["ID", "FECHA", "TOTAL", "FORMAPAGO", "IDCLIENTE"],
        [(100, "2026-01-15 10:30:00", 44.0, "EFECTIVO", None)],
    )
    staging.write_table(
        "DETALLEVENTA",
        ["ID", "IDVENTA", "IDPRODUCTO", "CANTIDAD", "PRECIO", "COSTO", "IMPORTE"],
        [(1, 100, 1, 2, 22.0, 12.0, 44.0)],
    )
    staging.write_table(
        "CREDITOS",
        ["ID", "IDCLIENTE", "MONTO", "ABONADO", "FECHA", "PAGADO"],
        [(5, 7, 150.0, 40.0, "2026-01-10 09:00:00", "N")],
    )
    staging.write_table(
        "GASTOS",
        ["ID", "FECHA", "CONCEPTO", "MONTO", "CATEGORIA"],
        [(1, "2026-01-05", "Renta del local", 3500.0, "Renta")],
    )
    staging.close()
    return str(path)


def test_inspect_lee_la_ods_sin_firebird(tmp_path):
    """El encabezado de un .FDB se puede diagnosticar sin motor instalado."""
    import struct

    header = bytearray(4096)
    header[0] = 1  # página de encabezado
    struct.pack_into("<H", header, 16, 16384)  # page_size
    struct.pack_into("<H", header, 18, 0x800B)  # ODS 11 + bandera Firebird
    struct.pack_into("<H", header, 62, 0)  # ods_minor

    path = tmp_path / "fake.fdb"
    path.write_bytes(bytes(header))

    info = inspect_file(path)
    assert info.ods_major == 11
    assert info.is_firebird
    assert info.page_size == 16384
    assert "2.5" in info.recommended_engine


def test_perfil_resuelve_nombres_de_eleventa(tmp_path):
    staging_path = _fake_eleventa(tmp_path / "staging.db")

    with StagingDB(staging_path) as staging:
        profile = build_profile(staging)

    assert profile.entities["products"].source_table == "PRODUCTOS"
    assert profile.entities["categories"].source_table == "DEPARTAMENTOS"
    assert profile.entities["sale_items"].source_table == "DETALLEVENTA"

    products = profile.entities["products"].columns
    assert products["name"] == "DESCRIPCION"
    assert products["sale_price"] == "PRECIO"
    assert products["cost_price"] == "COSTO"
    assert products["stock"] == "EXISTENCIA"


def test_carga_completa(db, tmp_path):
    staging_path = _fake_eleventa(tmp_path / "staging.db")
    with StagingDB(staging_path) as staging:
        profile = build_profile(staging)

    report = load_from_staging(staging_path, profile)

    assert report.created["products"] == 3
    assert report.created["categories"] == 2

    activos = catalog_service.list_products()
    assert len(activos) == 2  # el marcado con ACTIVO='N' queda inactivo

    refresco = catalog_service.find_for_sale("7501")
    assert refresco.name == "Coca Cola 600"
    assert refresco.sale_price == 22.0
    assert refresco.category_name == "Bebidas"

    fiados = loans_service.list_pending()
    assert len(fiados) == 1
    assert fiados[0].customer_name == "Doña Mary"
    assert fiados[0].pending == 110.0


def test_carga_es_idempotente(db, tmp_path):
    """Correrla dos veces actualiza, no duplica."""
    staging_path = _fake_eleventa(tmp_path / "staging.db")
    with StagingDB(staging_path) as staging:
        profile = build_profile(staging)

    load_from_staging(staging_path, profile)
    second = load_from_staging(staging_path, profile)

    assert second.created.get("products", 0) == 0
    assert second.updated["products"] == 3
    assert len(catalog_service.list_products(include_inactive=True)) == 3


def test_dry_run_no_escribe(db, tmp_path):
    staging_path = _fake_eleventa(tmp_path / "staging.db")
    with StagingDB(staging_path) as staging:
        profile = build_profile(staging)

    load_from_staging(staging_path, profile, dry_run=True)

    assert catalog_service.list_products() == []
