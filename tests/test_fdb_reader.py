"""Pruebas del lector de Firebird en Python puro (`zyra.migration.eleventa.fdb_reader`).

Las que usan el archivo real se omiten si no está. Rutas, por orden: `ZYRA_TEST_FDB`, `migration db/PDVDATA.FDB`.
El oráculo (`pdv.sqlite`, sacado de un Firebird real por otro camino) se toma de `ZYRA_TEST_ORACLE`.
"""

from __future__ import annotations

import os
import random
import sqlite3
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest

from zyra.migration.eleventa import fdb_reader as fr
from zyra.migration.eleventa.fdb_reader import FdbError, FdbFile

ROOT = Path(__file__).resolve().parent.parent


def _real_fdb() -> Path | None:
    for candidate in (os.environ.get("ZYRA_TEST_FDB"), ROOT / "migration db" / "PDVDATA.FDB"):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


def _oracle() -> Path | None:
    path = os.environ.get("ZYRA_TEST_ORACLE")
    return Path(path) if path and Path(path).exists() else None


needs_fdb = pytest.mark.skipif(_real_fdb() is None, reason="sin PDVDATA.FDB (ZYRA_TEST_FDB)")
needs_oracle = pytest.mark.skipif(
    _real_fdb() is None or _oracle() is None, reason="sin PDVDATA.FDB u oráculo (ZYRA_TEST_ORACLE)"
)


# ── unitarias, sin archivo real ──────────────────────────────────────────────────────────────


def test_decompress_casos_validos():
    assert fr.decompress(b"") == b""
    assert fr.decompress(bytes([3]) + b"abc") == b"abc"
    assert fr.decompress(bytes([0xFD]) + b"x") == b"xxx"  # -3: repite 3 veces
    assert fr.decompress(bytes([0]) + bytes([2]) + b"hi") == b"hi"  # el control 0 se ignora
    mixto = bytes([2, 7, 0xDE, 0xE0, 0, 1, 9])  # 2 literales, 32 ceros, 1 literal
    assert fr.decompress(mixto) == bytes([7, 0xDE]) + bytes(32) + bytes([9])


@pytest.mark.parametrize("roto", [bytes([5]) + b"a", bytes([0xFE])])
def test_decompress_truncado_falla(roto):
    with pytest.raises(FdbError):
        fr.decompress(roto)


def test_decode_text_win1252():
    assert fr.decode_text(bytes([0x4D, 0x55, 0xD1, 0x45, 0x43, 0x41])) == "MUÑECA"
    assert fr.decode_text(b"\x80") == "€"
    assert fr.decode_text(b"\x81")  # indefinido en cp1252: no debe fallar


def test_hora_de_firebird():
    assert fr._time(0) == time(0, 0, 0)
    assert fr._time(13 * 36_000_000 + 17 * 600_000 + 22 * 10_000 + 1640) == time(13, 17, 22, 164_000)
    with pytest.raises(FdbError):
        fr._time(86_400 * 10_000)


def test_nombre_de_identificador():
    assert fr._name(b"PRODUCTOS" + b" " * 22) == "PRODUCTOS"
    assert fr._name(b"MU\xd1ECA") == ""  # un nombre no ASCII no es una fila válida


def _desc(dtype, length, offset=0, scale=0, sub=0):
    return fr._Desc(dtype, scale, length, sub, offset)


def test_decodificar_valores_nativos():
    f = FdbFile.__new__(FdbFile)  # los tipos simples no necesitan archivo
    rec = bytes([0xFF, 0xFF, 0xFF, 0xFF]) + (1_650_000).to_bytes(8, "little", signed=True) + b"ab   "
    assert f._value(rec, _desc(fr._DT_LONG, 4)) == -1
    assert f._value(rec, _desc(fr._DT_INT64, 8, 4, scale=-4)) == Decimal("165.0000")  # exacto, no 165.0
    assert str(f._value(rec, _desc(fr._DT_INT64, 8, 4, scale=-4))) == "165.0000"
    assert f._value(rec, _desc(fr._DT_TEXT, 5, 12)) == "ab"  # CHAR sin el relleno
    assert f._value(b"\x00\x00\x00\x00", _desc(fr._DT_DATE, 4)) == date(1858, 11, 17)
    dia = (40587).to_bytes(4, "little", signed=True)
    assert f._value(dia, _desc(fr._DT_DATE, 4)) == date(1970, 1, 1)
    ts = dia + (13 * 36_000_000).to_bytes(4, "little")
    assert f._value(ts, _desc(fr._DT_TIMESTAMP, 8)) == datetime(1970, 1, 1, 13, 0, 0)


@pytest.mark.parametrize(
    "desc",
    [
        _desc(fr._DT_LONG, 4, offset=100),  # fuera del registro
        _desc(fr._DT_LONG, 1),  # menor que el tipo
        _desc(fr._DT_VARYING, 10),  # longitud interna mayor que la columna
        _desc(fr._DT_LONG, 4, offset=-4),
        _desc(99, 4),  # tipo desconocido
        _desc(fr._DT_LONG, 4, scale=-40),  # escala imposible
    ],
)
def test_descriptor_dañado_falla_con_error_claro(desc):
    f = FdbFile.__new__(FdbFile)
    with pytest.raises(FdbError):
        f._value(bytes([0xFF, 0xFF, 0xFF, 0xFF, 0, 0, 0, 0]), desc)


def test_rechaza_archivos_que_no_son_firebird(tmp_path):
    vacio = tmp_path / "vacio.fdb"
    vacio.write_bytes(b"")
    basura = tmp_path / "basura.fdb"
    basura.write_bytes(os.urandom(4096))
    no_firebird = tmp_path / "ib.fdb"
    cab = bytearray(8192)
    cab[0], cab[16], cab[17], cab[18], cab[19] = 1, 0, 16, 11, 0  # sin el bit 0x8000: InterBase
    no_firebird.write_bytes(bytes(cab))
    ods12 = tmp_path / "ods12.fdb"
    cab[18], cab[19] = 12, 0x80
    ods12.write_bytes(bytes(cab))
    pagina_mala = tmp_path / "pag.fdb"
    cab[16], cab[17], cab[18], cab[19] = 0, 0x0C, 11, 0x80  # página de 3072: no es potencia de 2
    pagina_mala.write_bytes(bytes(cab))
    for path in (vacio, basura, no_firebird, ods12, pagina_mala, tmp_path / "no_existe.fdb"):
        with pytest.raises(FdbError):
            FdbFile(path)


# ── contra el archivo real ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def fdb():
    with FdbFile(_real_fdb()) as handle:
        yield handle


@needs_fdb
def test_abre_sin_firebird_y_lista_las_tablas(fdb):
    assert (fdb.ods_major, fdb.ods_minor) == (11, 0)
    tablas = fdb.list_tables()
    assert len(tablas) == 77 and "PRODUCTOS" in tablas and "VENTATICKETS" in tablas
    assert not any(t.startswith("RDB$") for t in tablas)


@needs_fdb
def test_medidas_valores_exactos(fdb):
    columnas, filas = fdb.read_table("MEDIDAS")
    assert columnas == ["ID", "UNIDAD_ENTEROS", "UNIDAD_FRACCIONES", "FACTOR", "ACTIVO"]
    assert sorted(filas) == [
        (1, "PZA", "", 1, "1"),
        (2, "NO APLICA", "", 1, "0"),
        (3, "M", "CM", 100, "0"),
        (4, "KG", "G", 1000, "1"),
        (5, "L", "ML", 1000, "0"),
        (6, "H", "MIN", 60, "0"),
    ]


@needs_fdb
def test_conteo_de_filas_y_claves(fdb):
    assert sum(fdb.row_count(t) for t in fdb.list_tables()) == 28_337
    assert fdb.row_count("VENTATICKETS") == 2_945
    claves = fdb.primary_keys()
    assert claves["PRODUCTOS"] == ["ID"]
    assert claves["FACTURAS_ABONOS"] == ["FACTURA_ID", "ABONO_ID", "FACTURA_PADRE_ID"]
    assert len(claves) == 68


@needs_fdb
def test_generadores_y_not_null(fdb):
    generadores = {g.name: g.value for g in fdb.generators() if not g.system}
    assert len(generadores) == 70
    assert generadores["GEN_VENTATICKETS_ID"] == 4937 and generadores["GEN_VENTATICKETS_ARTICULOS_ID"] == 10597
    # NOT NULL que viene del dominio (TRFC, TTIPOVENTA...) y no de la propia columna
    assert {c["name"]: c for c in fdb.describe_table("PRODUCTOS")}["TVENTA"]["not_null"] is True


@needs_fdb
def test_los_decimales_salen_exactos(fdb):
    columnas, filas = fdb.read_table("PRODUCTOS")
    pventa = [f[columnas.index("PVENTA")] for f in filas]
    assert all(isinstance(v, Decimal) for v in pventa)
    assert sum(pventa) == Decimal("120292.2500")


@needs_oracle
def test_las_77_tablas_son_identicas_al_oraculo(fdb):
    """Cada celda de cada tabla contra `pdv.sqlite`, que salió de un Firebird real por otro camino."""
    db = sqlite3.connect(f"file:{_oracle()}?mode=ro", uri=True)
    claves = fdb.primary_keys()
    celdas = 0
    for tabla in fdb.list_tables():
        columnas, filas = fdb.read_table(tabla)
        info = db.execute(f'pragma table_info("{tabla}")').fetchall()
        assert columnas == [r[1] for r in info], tabla
        decl = {r[1]: r[2] for r in info}
        esperado = [dict(zip(columnas, r)) for r in db.execute(f'select * from "{tabla}"')]
        leido = [dict(zip(columnas, r)) for r in filas]
        assert len(leido) == len(esperado), tabla
        orden = claves.get(tabla) or columnas
        leido.sort(key=lambda r: tuple(str(r[c]) for c in orden))
        esperado.sort(key=lambda r: tuple(str(r[c]) for c in orden))
        for g, w in zip(leido, esperado):
            for c in columnas:
                celdas += 1
                a, b = g[c], w[c]
                if isinstance(a, Decimal):
                    a = float(a)
                if hasattr(a, "isoformat"):
                    a = a.isoformat()
                if decl[c] == "INTEGER" and a in ("t", "f"):
                    a = 1 if a == "t" else 0
                assert a == b or (
                    isinstance(a, (int, float)) and isinstance(b, (int, float)) and float(a) == float(b)
                ), (tabla, c, a, b)
    assert celdas == 355_670


# ── archivo dañado ───────────────────────────────────────────────────────────────────────────


def _recorrer(path: Path) -> None:
    """Todo lo que usaría el importador. Debe terminar o dar FdbError, jamás otra excepción ni un bucle."""
    try:
        with FdbFile(path) as f:
            f.list_tables()
            f.primary_keys()
            f.generators()
            for tabla in ("MEDIDAS", "CONFIGURACION", "PRODUCTOS", "USUARIOS"):
                f.describe_table(tabla)
                f.read_table(tabla)
                f.row_count(tabla)
    except FdbError:
        pass


@needs_fdb
def test_archivo_dañado_nunca_provoca_excepciones_internas(tmp_path):
    """Mutaciones dirigidas a lo frágil: tabla de slots, longitudes, punteros de fragmento, descriptores y BLOB.

    Debe terminar o dar FdbError. Se exige además que una parte termine en FdbError: si ninguna lo hiciera, las
    mutaciones no estarían golpeando nada y la prueba no demostraría nada.
    """
    original = _real_fdb().read_bytes()
    rng = random.Random(7)
    destino = tmp_path / "dañado.fdb"
    resultados = {"ok": 0, "error_claro": 0}

    def probar(datos: bytes):
        destino.write_bytes(datos)
        try:
            with FdbFile(destino) as f:
                f.list_tables()
                f.primary_keys()
                f.generators()
                for tabla in ("MEDIDAS", "CONFIGURACION", "PRODUCTOS", "USUARIOS", "VENTATICKETS_ARTICULOS"):
                    f.describe_table(tabla)
                    f.read_table(tabla)
                    f.row_count(tabla)
            resultados["ok"] += 1
        except FdbError:
            resultados["error_claro"] += 1

    for _ in range(6):  # truncado
        probar(original[: rng.randrange(len(original))])

    with FdbFile(_real_fdb()) as f:
        ps = f.page_size
        rels = [fr._REL_RELATIONS, fr._REL_RELATION_FIELDS, fr._REL_FORMATS, fr._REL_FIELDS, fr._REL_GENERATORS]
        rels += [r.id for r in f.relations() if r.name in ("MEDIDAS", "CONFIGURACION", "PRODUCTOS", "VENTATICKETS_ARTICULOS")]
        datos_pg = [pg for rel in rels for pg in f._data_pages(rel)]
        punteros = [n for lst in f._pointer_pages.values() for _s, n in lst]

    def mutar(pg: int, region: range, cuantos: int, valores=None):
        datos = bytearray(original)
        for _ in range(cuantos):
            datos[pg * ps + rng.choice(region)] = rng.choice(valores) if valores else rng.randrange(256)
        probar(bytes(datos))

    for _ in range(70):  # tabla de slots y cabecera de página de datos (offsets y longitudes)
        pg = rng.choice(datos_pg)
        mutar(pg, range(16, 24 + 4 * 60), rng.randrange(1, 6), valores=[0x00, 0x01, 0x7F, 0xFF])
    for _ in range(60):  # contenido de registros: banderas, punteros de fragmento, longitudes de BLOB y de VARCHAR
        mutar(rng.choice(datos_pg), range(ps - 3000, ps), rng.randrange(1, 12))
    for _ in range(30):  # páginas de puntero
        mutar(rng.choice(punteros), range(16, 24 + 4 * 40), rng.randrange(1, 5))
    for _ in range(10):  # encabezado de la base y página de generadores
        mutar(rng.choice([0, *f._generator_pages.values()]), range(0, 100), rng.randrange(1, 4))

    assert sum(resultados.values()) >= 170
    assert resultados["error_claro"] >= 10, f"las mutaciones no golpean nada: {resultados}"


def _parchar(tmp_path: Path, editar) -> Path:
    """Copia del archivo real con `editar(datos, lector)` aplicado."""
    datos = bytearray(_real_fdb().read_bytes())
    with FdbFile(_real_fdb()) as f:
        editar(datos, f)
    destino = tmp_path / "parchado.fdb"
    destino.write_bytes(bytes(datos))
    return destino


@needs_fdb
def test_fragmento_que_apunta_a_si_mismo_no_cuelga(tmp_path):
    def ciclo(datos, f):
        ps, hecho = f.page_size, 0
        for pg in f._data_pages(fr._REL_RELATIONS):
            for i in range(fr._u16(datos, pg * ps + 22)):
                off = fr._u16(datos, pg * ps + 24 + 4 * i)
                if off and fr._u16(datos, pg * ps + off + 10) & fr._F_INCOMPLETE:
                    base = pg * ps + off
                    datos[base + 16 : base + 20] = pg.to_bytes(4, "little")  # f_page: esta misma página
                    datos[base + 20 : base + 22] = i.to_bytes(2, "little")  # f_line: este mismo registro
                    hecho += 1
        assert hecho > 0  # el archivo real tiene filas fragmentadas

    with pytest.raises(FdbError):
        FdbFile(_parchar(tmp_path, ciclo))  # al abrir verifica el catálogo, que recorre esas filas


@needs_fdb
def test_blob_con_longitud_imposible_no_reserva_memoria(tmp_path):
    def inflar(datos, f):
        ps, hecho = f.page_size, 0
        for pg in f._data_pages(fr._REL_FORMATS):
            for i in range(fr._u16(datos, pg * ps + 22)):
                off = fr._u16(datos, pg * ps + 24 + 4 * i)
                if off and fr._u16(datos, pg * ps + off + 10) & fr._F_BLOB:
                    base = pg * ps + off
                    datos[base + 20 : base + 24] = (0xFFFFFFF0).to_bytes(4, "little")  # longitud declarada: ~4 GB
                    hecho += 1
        assert hecho > 0

    with FdbFile(_parchar(tmp_path, inflar)) as f:
        with pytest.raises(FdbError):
            f.read_table("PRODUCTOS")  # necesita el descriptor de formato, que es ese BLOB
