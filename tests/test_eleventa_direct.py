"""Pruebas de la migración directa de Eleventa al esquema v2 (`zyra.migration.eleventa.direct`).

Las que usan el archivo real se omiten si no está (`ZYRA_TEST_FDB` o `migration db/PDVDATA.FDB`).
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from zyra.migration.eleventa import direct
from zyra.migration.eleventa.direct import (
    MigrationError,
    classify_movement,
    migrate,
    reason_of,
    stamp,
    to_cents,
    to_milli,
)

ROOT = Path(__file__).resolve().parent.parent


def _real_fdb() -> Path | None:
    for candidate in (os.environ.get("ZYRA_TEST_FDB"), ROOT / "migration db" / "PDVDATA.FDB"):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


needs_fdb = pytest.mark.skipif(_real_fdb() is None, reason="sin PDVDATA.FDB (ZYRA_TEST_FDB)")


# ── conversiones, sin archivo real ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("valor", "centavos", "redondeado"),
    [
        (Decimal("165.0000"), 16500, False),
        (Decimal("0.035"), 4, True),  # 3.5 centavos: redondeo comercial hacia arriba
        (Decimal("0.034"), 3, True),
        (Decimal("12.50"), 1250, False),
        (Decimal("-0.005"), -1, True),
        (0, 0, False),
        (None, None, False),
    ],
)
def test_a_centavos_exacto(valor, centavos, redondeado):
    assert to_cents(valor) == (centavos, redondeado)


def test_a_centavos_no_usa_coma_flotante():
    assert to_cents(Decimal("1.15")) == (115, False)  # 1.15 * 100 en float da 114.99999999999999


@pytest.mark.parametrize(
    ("valor", "milesimas", "redondeado"),
    [(1.0, 1000, False), (2.5, 2500, False), (0.1, 100, False), (9.999999747378752e-05, 0, True), (None, None, False)],
)
def test_a_milesimas(valor, milesimas, redondeado):
    assert to_milli(valor) == (milesimas, redondeado)


def test_motivos_de_ajuste_escritos_a_mano_caen_en_la_lista():
    esperado = {
        "Ajuste: precio": "precio",
        "Ajuste: CAMBIO DE PRECIO": "precio",
        "Ajuste: precio del costo": "precio",
        "Ajuste: cantidad": "cantidad",
        "Ajuste: CATIDAD": "cantidad",  # los errores de dedo de verdad
        "Ajuste: cantiddad existente": "cantidad",
        "Ajuste: ya no hay": "cantidad",
        "Ajuste: precio y cantidad ": "precio_y_cantidad",
        "Ajuste: motivo precio y agotado": "precio_y_cantidad",
        "Ajuste: costo": "costo",
        "Ajuste de inventario #7": "cantidad",
        "Ajuste: Axel": "otro",
    }
    for texto, motivo in esperado.items():
        assert reason_of(texto) == motivo, texto


def test_signo_de_los_movimientos_de_eleventa():
    assert classify_movement("Venta #12") == (None, -1)
    assert classify_movement("Devolución de venta #12") == ("devolucion", -1)
    assert classify_movement("Alta inicial de producto") == ("inicial", 1)
    assert classify_movement("Recepción de inventario #4") == ("compra", 1)
    assert classify_movement("Ajuste: precio") == ("ajuste", 1)


def test_fecha_en_el_formato_de_sqlalchemy():
    from datetime import datetime

    assert stamp(datetime(2023, 4, 6, 13, 17, 22)) == "2023-04-06 13:17:22"
    assert stamp(datetime(2023, 4, 6, 12, 41, 15, 164000)) == "2023-04-06 12:41:15.164000"
    assert stamp(None) is None


# ── migración del archivo real ───────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def migrada(tmp_path_factory):
    destino = tmp_path_factory.mktemp("v2") / "zyra_v2.sqlite"
    reporte = migrate(_real_fdb(), destino)
    return reporte, destino


def _q(destino: Path, sql: str, *args):
    with sqlite3.connect(f"file:{destino}?mode=ro", uri=True) as db:
        return db.execute(sql, args).fetchall()


@needs_fdb
def test_todos_los_controles_cuadran(migrada):
    reporte, _destino = migrada
    fallas = [c for c in reporte.controls if not c.ok]
    assert reporte.ok, "\n".join(f"{c.name}: esperado {c.expected}, obtenido {c.actual}" for c in fallas)


@needs_fdb
def test_cifras_del_archivo_de_la_tienda(migrada):
    _reporte, d = migrada
    assert _q(d, "SELECT COUNT(*) FROM products")[0][0] == 635
    assert _q(d, "SELECT COUNT(*), SUM(total) FROM sales WHERE status='cerrada'")[0] == (2931, 74_172_325)  # $741,723.25
    assert _q(d, "SELECT COUNT(*) FROM sales WHERE status='cancelada'")[0][0] == 13
    assert _q(d, "SELECT COUNT(*) FROM sale_items")[0][0] == 4647
    assert _q(d, "SELECT COUNT(*) FROM sale_items WHERE product_id IS NULL")[0][0] == 3298  # comunes: no se pierde ninguna
    assert _q(d, "SELECT COUNT(*) FROM sale_items WHERE unit_cost IS NULL")[0][0] == 2710  # costo desconocido, no 0
    assert _q(d, "SELECT COUNT(*) FROM sale_items WHERE unit_cost = 0")[0][0] == 0
    assert _q(d, "SELECT COUNT(*) FROM legacy_generators WHERE system=0")[0][0] == 70
    assert _q(d, "SELECT value FROM legacy_generators WHERE name='GEN_VENTATICKETS_ID'")[0][0] == 4937
    assert _q(d, "SELECT COUNT(*) FROM cash_sessions")[0][0] == 856


@needs_fdb
def test_la_base_resultante_es_integra(migrada):
    _reporte, d = migrada
    assert _q(d, "PRAGMA integrity_check") == [("ok",)]
    assert _q(d, "PRAGMA foreign_key_check") == []


@needs_fdb
def test_nada_se_importa_como_dinero_flotante(migrada):
    """Todo importe y toda cantidad son enteros (centavos / milésimas)."""
    _reporte, d = migrada
    for tabla, columna in (("sales", "total"), ("sale_items", "unit_price"), ("sale_items", "subtotal"),
                           ("products", "sale_price"), ("products", "stock"), ("stock_entries", "quantity")):
        assert _q(d, f"SELECT COUNT(*) FROM {tabla} WHERE typeof({columna}) NOT IN ('integer','null')")[0][0] == 0, (tabla, columna)


@needs_fdb
def test_normalizacion_es_reversible_y_conserva_acentos(migrada):
    _reporte, d = migrada
    assert _q(d, "SELECT COUNT(*) FROM products WHERE name LIKE '%Ñ%'")[0][0] > 0  # los acentos se conservan
    assert _q(d, "SELECT COUNT(*) FROM products WHERE name <> UPPER(name) AND name NOT GLOB '*[ñáéíóú]*'")[0][0] == 0
    # cada cambio de texto guarda lo que había: aplicar la regla al "antes" da exactamente el "después"
    from zyra.core.text import upper

    for antes, despues in _q(d, "SELECT before, after FROM migration_changes WHERE rule='texto_mayusculas'"):
        assert upper(antes) == despues


@needs_fdb
def test_las_ventas_conservan_folio_y_cancelacion(migrada):
    _reporte, d = migrada
    folios = [r[0] for r in _q(d, "SELECT folio FROM sales ORDER BY folio")]
    assert folios == list(range(1, 2945))  # consecutivos, sin huecos, con las 13 canceladas dentro


@needs_fdb
def test_el_cierre_sin_conteo_no_se_importa_como_perdida(migrada):
    _reporte, d = migrada
    assert _q(d, "SELECT COUNT(*) FROM cash_movements WHERE reason LIKE '%faltante%'")[0][0] == 0
    assert _q(d, "SELECT COUNT(*) FROM cash_sessions WHERE counted_amount IS NOT NULL")[0][0] == 0
    assert _q(d, "SELECT COUNT(*) FROM migration_changes WHERE rule='faltante_no_importado_cierre_sin_conteo'")[0][0] == 82


@needs_fdb
def test_el_original_no_se_modifica_y_el_destino_es_siempre_nuevo(tmp_path):
    antes = hashlib.sha256(_real_fdb().read_bytes()).hexdigest()
    destino = tmp_path / "nuevo.sqlite"
    reporte = migrate(_real_fdb(), destino)
    assert hashlib.sha256(_real_fdb().read_bytes()).hexdigest() == antes == reporte.sha256
    with pytest.raises(MigrationError):  # no se escribe sobre una base existente
        migrate(_real_fdb(), destino)
    assert migrate(_real_fdb(), destino, overwrite=True).ok


@needs_fdb
def test_misma_entrada_mismos_datos(tmp_path):
    def foto(path):
        with sqlite3.connect(path) as db:
            tablas = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name<>'migration_runs'")]
            return {t: db.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tablas}

    a, b = tmp_path / "a.sqlite", tmp_path / "b.sqlite"
    migrate(_real_fdb(), a)
    migrate(_real_fdb(), b)
    assert foto(a) == foto(b)


@needs_fdb
def test_un_error_no_deja_un_archivo_a_medias(tmp_path, monkeypatch):
    monkeypatch.setattr(direct, "_PAYMENT_METHODS", {})  # fuerza "forma de pago no reconocida" a la mitad de la carga
    destino = tmp_path / "no_debe_existir.sqlite"
    with pytest.raises(MigrationError):
        migrate(_real_fdb(), destino)
    assert not destino.exists()
    assert not list(tmp_path.glob("*parcial*"))


@needs_fdb
def test_los_controles_detectan_una_migracion_defectuosa(tmp_path, monkeypatch):
    """Si la conversión de dinero pierde centavos, la conciliación TIENE que fallar (si no, no sirve de nada)."""
    original = direct.to_cents

    def trunca(valor):
        cents, rounded = original(valor)
        return (cents - 1 if cents and cents > 1000 else cents), rounded  # pierde un centavo en importes grandes

    monkeypatch.setattr(direct, "to_cents", trunca)
    reporte = migrate(_real_fdb(), tmp_path / "defectuosa.sqlite")
    assert not reporte.ok
    assert any(not c.ok for c in reporte.controls if "total" in c.name.lower() or "línea" in c.name.lower())
    assert _q(tmp_path / "defectuosa.sqlite", "SELECT status FROM migration_runs")[0][0] == "con_diferencias"
