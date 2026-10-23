"""Lector de archivos Firebird 2.x (ODS 11) en Python puro.

Abre el `PDVDATA.FDB` de Eleventa **directamente**: no necesita Firebird, ni Docker, ni la DLL de Eleventa, ni
`fdb`/`firebird-driver`. Sólo usa la biblioteca estándar, así que funciona igual en Windows y Mac.

Es un port del lector de referencia en Go validado contra el catálogo de un Firebird real: 77 tablas, 28 337 filas y
355 670 celdas idénticas (ver `docs/LECTOR_FIREBIRD.md`). Cumple la misma interfaz que `FirebirdSource` (`list_tables`,
`describe_table`, `read_table`, `row_count`) para sustituirlo sin tocar el resto de la migración.

Estructura del archivo (ODS 11, little-endian):

    página        tipo u8 @0 · … (16 bytes de cabecera)
    pointer page  sequence u32 @16 · relation u16 @26 · count u16 @24 · página[count] u32 @32
    data page     sequence u32 @16 · relation u16 @20 · count u16 @22 · [offset u16, longitud u16] @24
    registro      transaction u32 @0 · b_page u32 @4 · b_line u16 @8 · flags u16 @10 · formato u8 @12 · datos @13
                  (cabeza de un registro fragmentado: f_page u32 @16, f_line u16 @20, datos @22)

El archivo no es de confianza: toda lectura se valida y cualquier inconsistencia termina en `FdbError` con un mensaje claro
(se **falla fuerte**: nunca se omite en silencio una fila que no se entiende).

Límites conocidos (ver el documento): no lee BLOB de nivel 1 o 2, no consulta el estado de las transacciones (TIP) y
los desplazamientos de las tablas del sistema se midieron en archivos ODS 11.0 de Eleventa.
"""

from __future__ import annotations

import functools
import mmap
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from .source import FirebirdUnavailable


class FdbError(FirebirdUnavailable):
    """El archivo no se puede leer: dañado, de otra versión o con una estructura no soportada."""


_CORRUPT = (struct.error, IndexError, OverflowError, MemoryError, ValueError, UnicodeError, RecursionError)


def _guarded(fn):
    """Un archivo dañado puede disparar errores internos (índice fuera de rango, struct…): se entregan como FdbError."""

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except FdbError:
            raise
        except _CORRUPT as exc:
            raise FdbError(f"{self.path.name}: archivo dañado ({type(exc).__name__}: {exc})") from exc

    return wrapper


# ── Constantes del formato ───────────────────────────────────────────────────────────────────

_PAGE_POINTER = 4
_PAGE_DATA = 5
_PAGE_GENERATOR = 9

_REC_HEADER = 13
_FRAG_HEADER = 22
_MAX_FRAGMENTS = 64

_F_DELETED = 1
_F_CHAIN = 2  # versión anterior de un registro
_F_FRAGMENT = 4  # pedazo de un registro (se cuenta con su cabeza)
_F_INCOMPLETE = 8  # cabeza de un registro fragmentado
_F_BLOB = 16
# 32 = rhd_delta: fila VIGENTE cuya versión anterior se guardó como diferencia. No es un BLOB.

# Relaciones del sistema (ids fijos en ODS 11). Se verifican por nombre al abrir.
_REL_FIELDS = 2
_REL_INDEX_SEGMENTS = 3
_REL_RELATION_FIELDS = 5
_REL_RELATIONS = 6
_REL_FORMATS = 8
_REL_GENERATORS = 20
_REL_CONSTRAINTS = 22
_SYSTEM_RELATIONS = {
    _REL_FIELDS: "RDB$FIELDS",
    _REL_INDEX_SEGMENTS: "RDB$INDEX_SEGMENTS",
    _REL_RELATION_FIELDS: "RDB$RELATION_FIELDS",
    _REL_RELATIONS: "RDB$RELATIONS",
    _REL_FORMATS: "RDB$FORMATS",
    _REL_GENERATORS: "RDB$GENERATORS",
    _REL_CONSTRAINTS: "RDB$RELATION_CONSTRAINTS",
}

# Desplazamientos dentro del registro descomprimido (medidos; ver docs/LECTOR_FIREBIRD.md).
_NAME_LEN = 31
_REL = {"id": 32, "system": 34, "format": 38, "name": 42}  # RDB$RELATIONS
_RF = {"field": 4, "relation": 35, "source": 66, "position": 288, "id": 306, "null": 392}  # RDB$RELATION_FIELDS
_FMT = {"relation": 4, "format": 6, "blob": 8}  # RDB$FORMATS
_DOM = {"name": 4, "null": 306}  # RDB$FIELDS
_SEG = {"index": 4, "field": 35, "position": 66}  # RDB$INDEX_SEGMENTS
_CON = {"name": 4, "type": 35, "relation": 46, "index": 83}  # RDB$RELATION_CONSTRAINTS
_GEN = {"name": 4, "id": 36, "system": 38}  # RDB$GENERATORS
_GEN_PAGE_HEADER = 32  # valores int64 desde @32 (medido: con 24 sólo coincidían 30 de 70 generadores)
_BLOB_HEADER = 28

# Tipos de columna (dtype) de Firebird 2.x.
_DT_TEXT, _DT_VARYING = 1, 3
_DT_SHORT, _DT_LONG, _DT_REAL, _DT_DOUBLE = 8, 9, 11, 12
_DT_DATE, _DT_TIME, _DT_TIMESTAMP, _DT_BLOB, _DT_INT64 = 14, 15, 16, 17, 19
_MIN_LENGTH = {
    _DT_VARYING: 2, _DT_SHORT: 2, _DT_LONG: 4, _DT_REAL: 4, _DT_DATE: 4, _DT_TIME: 4,
    _DT_INT64: 8, _DT_DOUBLE: 8, _DT_TIMESTAMP: 8, _DT_BLOB: 8,
}
_TYPE_NAMES = {
    _DT_TEXT: "CHAR", _DT_VARYING: "VARCHAR", _DT_SHORT: "SMALLINT", _DT_LONG: "INTEGER", _DT_INT64: "BIGINT",
    _DT_REAL: "FLOAT", _DT_DOUBLE: "DOUBLE", _DT_DATE: "DATE", _DT_TIME: "TIME", _DT_TIMESTAMP: "TIMESTAMP",
    _DT_BLOB: "BLOB",
}

_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_DESC = struct.Struct("<BbHhHI")  # dtype, scale, length, sub_type, flags, offset (12 bytes)
_EPOCH = date(1858, 11, 17)  # día 0 de las fechas de Firebird

_WIN1252 = [
    (bytes([c]).decode("cp1252", errors="ignore") or chr(c)) if c >= 0x80 else chr(c) for c in range(256)
]


def _u16(b, o: int) -> int:
    return _U16.unpack_from(b, o)[0]


def _u32(b, o: int) -> int:
    return _U32.unpack_from(b, o)[0]


def decode_text(raw) -> str:
    """Bytes Windows-1252 a texto. Eleventa escribe en WIN1252 aunque la base declare `CHARACTER SET NONE`."""
    raw = bytes(raw)
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:  # 0x81, 0x8D, 0x8F, 0x90, 0x9D no existen en cp1252: se conservan como control C1
        return "".join(_WIN1252[c] for c in raw)


def _name(raw) -> str:
    """Nombre de identificador de Firebird: ASCII imprimible con relleno de espacios o ceros."""
    raw = bytes(raw).rstrip(b" \x00")
    if any(c < 0x20 or c > 0x7E for c in raw):
        return ""
    return raw.decode("ascii")


def decompress(buf) -> bytes:
    """Deshace la compresión RLE de registros: control n con signo; n>0 copia n bytes, n<0 repite el siguiente -n veces."""
    out = bytearray()
    i, n = 0, len(buf)
    while i < n:
        c = buf[i]
        i += 1
        if c == 0:
            continue
        if c < 128:
            if i + c > n:
                raise FdbError("registro comprimido truncado")
            out += buf[i : i + c]
            i += c
        else:
            if i >= n:
                raise FdbError("registro comprimido truncado")
            out += bytes((buf[i],)) * (256 - c)
            i += 1
    return bytes(out)


@dataclass(frozen=True)
class _Desc:
    dtype: int
    scale: int
    length: int
    sub_type: int
    offset: int

    @property
    def type_name(self) -> str:
        return _TYPE_NAMES.get(self.dtype, f"DTYPE({self.dtype})")


@dataclass(frozen=True)
class _Record:
    flags: int
    format: int
    data: bytes


@dataclass(frozen=True)
class Relation:
    id: int
    name: str
    system: bool
    format: int


@dataclass(frozen=True)
class Generator:
    name: str
    id: int
    system: bool
    value: int


@dataclass(frozen=True)
class _Column:
    name: str
    source: str  # dominio o campo base
    position: int  # orden lógico (el de SELECT *)
    id: int  # índice físico: posición del descriptor y bit del mapa de NULL
    not_null: bool


class FdbFile:
    """Archivo `.fdb` de Firebird 2.x abierto en sólo lectura."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._fh = None
        self._mm = None
        try:
            self._fh = self.path.open("rb")
            self._mm = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        except (OSError, ValueError) as exc:
            self.close()
            raise FdbError(f"No se pudo abrir {self.path}: {exc}") from exc
        try:
            self._open()
        except FdbError:
            self.close()
            raise
        except (struct.error, IndexError, OverflowError, MemoryError) as exc:
            self.close()
            raise FdbError(f"{self.path.name}: estructura dañada ({exc})") from exc

    # ── apertura ─────────────────────────────────────────────────────────────────────────────

    def _open(self) -> None:
        self._mv = memoryview(self._mm)
        mv = self._mv
        if len(mv) < 64 or mv[0] != 1:
            raise FdbError(f"{self.path.name} no parece una base Firebird/InterBase.")
        ps, raw = _u16(mv, 16), _u16(mv, 18)
        if ps < 1024 or ps & (ps - 1):
            raise FdbError(f"Tamaño de página inválido ({ps}).")
        if not raw & 0x8000:
            raise FdbError("Es una base InterBase, no Firebird.")
        self.page_size = ps
        self.ods_major, self.ods_minor = raw & 0x7FF, _u16(mv, 62)
        if self.ods_major != 11:
            raise FdbError(
                f"Sólo se soporta ODS 11 (Firebird 2.x); el archivo es ODS {self.ods_major}.{self.ods_minor}."
            )
        self.pages = len(mv) // ps

        self._pointer_pages: dict[int, list[tuple[int, int]]] = {}
        self._generator_pages: dict[int, int] = {}
        for n in range(self.pages):
            kind = mv[n * ps]
            if kind == _PAGE_POINTER:
                rel = _u16(mv, n * ps + 26)
                self._pointer_pages.setdefault(rel, []).append((_u32(mv, n * ps + 16), n))
            elif kind == _PAGE_GENERATOR:
                self._generator_pages[_u32(mv, n * ps + 16)] = n
        for pages in self._pointer_pages.values():
            pages.sort()

        self._data_pages_cache: dict[int, list[int]] = {}
        self._seq_cache: dict[int, dict[int, int]] = {}
        self._formats: dict[tuple[int, int], list[_Desc]] = {}
        self._relations: list[Relation] | None = None
        self.last_skipped: dict[str, int] = {}

        found = {r.id: r.name for r in self.relations() if r.system}
        for rid, name in _SYSTEM_RELATIONS.items():
            if found.get(rid) != name:
                raise FdbError(
                    f"La relación del sistema {rid} debería ser {name} y es {found.get(rid)!r}: "
                    "los desplazamientos medidos no aplican a este archivo."
                )

    def close(self) -> None:
        for name in ("_mv", "_mm", "_fh"):
            obj = getattr(self, name, None)
            if obj is not None:
                try:
                    obj.release() if name == "_mv" else obj.close()
                except (BufferError, ValueError):
                    pass
                setattr(self, name, None)

    def __enter__(self) -> FdbFile:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ── páginas y registros ──────────────────────────────────────────────────────────────────

    def _data_pages(self, rel: int) -> list[int]:
        if rel in self._data_pages_cache:
            return self._data_pages_cache[rel]
        out: list[int] = []
        mv, ps = self._mv, self.page_size
        for _seq, n in self._pointer_pages.get(rel, []):
            base = n * ps
            for i in range(_u16(mv, base + 24)):
                o = base + 32 + 4 * i
                if o + 4 > base + ps:
                    break
                pg = _u32(mv, o)
                if 0 < pg < self.pages:
                    out.append(pg)
        self._data_pages_cache[rel] = out
        return out

    def _slot(self, pg: int, line: int):
        mv, ps = self._mv, self.page_size
        if not 0 <= pg < self.pages or mv[pg * ps] != _PAGE_DATA:
            return None
        base = pg * ps
        if not 0 <= line < _u16(mv, base + 22) or 24 + 4 * line + 4 > ps:
            return None
        off, ln = _u16(mv, base + 24 + 4 * line), _u16(mv, base + 26 + 4 * line)
        if off == 0 or ln < _REC_HEADER or off + ln > ps:
            return None
        return mv[base + off : base + off + ln]

    def _assemble(self, first) -> bytes:
        out = bytearray()
        rec = first
        for _ in range(_MAX_FRAGMENTS):
            flags = _u16(rec, 10)
            header = _REC_HEADER
            if flags & _F_INCOMPLETE:
                header = _FRAG_HEADER
                if len(rec) < header:
                    raise FdbError("cabeza de registro fragmentado truncada")
            out += decompress(rec[header:])
            if not flags & _F_INCOMPLETE:
                return bytes(out)
            nxt = self._slot(_u32(rec, 16), _u16(rec, 20))
            if nxt is None:
                raise FdbError("fragmento de registro inexistente")
            rec = nxt
        raise FdbError("cadena de fragmentos demasiado larga o con ciclo")

    def _records(self, rel: int, *, decode: bool = True) -> Iterator[_Record | None]:
        """Cabezas vigentes de una relación. Con decode=False sólo se cuentan (se devuelve None).

        Lo que se descarta queda en `last_skipped`: borrados, versiones viejas, pedazos de fragmentos y BLOB.
        """
        skipped = {"borrados": 0, "versiones_viejas": 0, "fragmentos": 0, "blobs": 0, "dañados": 0}
        self.last_skipped = skipped
        mv, ps = self._mv, self.page_size
        for pg in self._data_pages(rel):
            base = pg * ps
            if mv[base] != _PAGE_DATA or _u16(mv, base + 20) != rel:
                skipped["dañados"] += 1
                continue
            for i in range(_u16(mv, base + 22)):
                if 24 + 4 * i + 4 > ps:
                    skipped["dañados"] += 1
                    break
                if _u16(mv, base + 24 + 4 * i) == 0:
                    continue  # slot libre
                rec = self._slot(pg, i)
                if rec is None:
                    skipped["dañados"] += 1
                    continue
                flags = _u16(rec, 10)
                if flags & _F_BLOB:
                    skipped["blobs"] += 1
                elif flags & _F_DELETED:
                    skipped["borrados"] += 1
                elif flags & _F_CHAIN:
                    skipped["versiones_viejas"] += 1
                elif flags & _F_FRAGMENT:
                    skipped["fragmentos"] += 1
                elif decode:
                    yield _Record(flags, rec[12], self._assemble(rec))
                else:
                    yield None

    # ── BLOB ─────────────────────────────────────────────────────────────────────────────────

    def _page_by_sequence(self, rel: int, seq: int) -> int | None:
        if rel not in self._seq_cache:
            self._seq_cache[rel] = {_u32(self._mv, pg * self.page_size + 16): pg for pg in self._data_pages(rel)}
        return self._seq_cache[rel].get(seq)

    def _read_blob(self, ident) -> bytes:
        """BLOB de nivel 0 (cabe en el registro). Los de nivel 1 y 2 terminan en `FdbError` en lugar de corromperse."""
        rel, num = _u16(ident, 0), _u32(ident, 4)
        per_page = (self.page_size - 24) // (4 + _REC_HEADER)
        pg = self._page_by_sequence(rel, num // per_page)
        rec = self._slot(pg, num % per_page) if pg is not None else None
        if rec is None or not _u16(rec, 10) & _F_BLOB or len(rec) < _BLOB_HEADER:
            raise FdbError("registro BLOB inválido o inexistente")
        if rec[12] != 0:
            raise FdbError(f"BLOB de nivel {rec[12]}: sólo se soporta el nivel 0")
        count, length = _u32(rec, 16), _u32(rec, 20)
        if length > len(rec):
            raise FdbError(f"longitud de BLOB imposible ({length})")
        out = bytearray()
        data = rec[_BLOB_HEADER:]
        for _ in range(count):
            if len(data) < 2:
                raise FdbError("BLOB truncado")
            n = _u16(data, 0)
            if 2 + n > len(data):
                raise FdbError("segmento de BLOB truncado")
            out += data[2 : 2 + n]
            data = data[2 + n :]
        if len(out) != length:
            raise FdbError(f"longitud del BLOB {len(out)}, esperada {length}")
        return bytes(out)

    # ── catálogo ─────────────────────────────────────────────────────────────────────────────

    @_guarded
    def relations(self) -> list[Relation]:
        if self._relations is None:
            rels = []
            for rec in self._records(_REL_RELATIONS):
                d = rec.data
                if len(d) < _REL["name"] + _NAME_LEN:
                    continue
                name = _name(d[_REL["name"] : _REL["name"] + _NAME_LEN])
                if name:
                    rels.append(
                        Relation(_u16(d, _REL["id"]), name, _u16(d, _REL["system"]) != 0, _u16(d, _REL["format"]))
                    )
            self._relations = sorted(rels, key=lambda r: r.id)
        return self._relations

    def _columns(self, table: str) -> list[_Column]:
        cols = []
        for rec in self._records(_REL_RELATION_FIELDS):
            d = rec.data
            if len(d) < _RF["null"] + 2 or _name(d[_RF["relation"] : _RF["relation"] + _NAME_LEN]) != table:
                continue
            cols.append(
                _Column(
                    name=_name(d[_RF["field"] : _RF["field"] + _NAME_LEN]),
                    source=_name(d[_RF["source"] : _RF["source"] + _NAME_LEN]),
                    position=_u16(d, _RF["position"]),
                    id=_u16(d, _RF["id"]),
                    not_null=_u16(d, _RF["null"]) == 1,
                )
            )
        return sorted(cols, key=lambda c: c.position)

    def _domains_not_null(self) -> set[str]:
        return {
            _name(r.data[_DOM["name"] : _DOM["name"] + _NAME_LEN])
            for r in self._records(_REL_FIELDS)
            if len(r.data) >= _DOM["null"] + 2 and _u16(r.data, _DOM["null"]) == 1
        }

    def _format(self, rel: int, number: int) -> list[_Desc]:
        key = (rel, number)
        if key in self._formats:
            return self._formats[key]
        ident = None
        for rec in self._records(_REL_FORMATS):
            d = rec.data
            if len(d) >= _FMT["blob"] + 8 and _u16(d, _FMT["relation"]) == rel and _u16(d, _FMT["format"]) == number:
                ident = d[_FMT["blob"] : _FMT["blob"] + 8]
        if ident is None:
            raise FdbError(f"formato {number} de la relación {rel} no encontrado")
        blob = self._read_blob(ident)
        if not blob or len(blob) % _DESC.size:
            raise FdbError(f"descriptor de formato de {len(blob)} bytes no es múltiplo de {_DESC.size}")
        descs = []
        for o in range(0, len(blob), _DESC.size):
            dtype, scale, length, sub_type, _flags, offset = _DESC.unpack_from(blob, o)
            descs.append(_Desc(dtype, scale, length, sub_type, offset))
        self._formats[key] = descs
        return descs

    def _table(self, name: str) -> tuple[Relation, list[_Column], list[_Desc]]:
        rel = next((r for r in self.relations() if r.name == name and not r.system), None)
        if rel is None:
            raise FdbError(f"La tabla {name!r} no existe en el archivo.")
        cols = self._columns(name)
        ids = sorted(c.id for c in cols)
        if ids != list(range(len(cols))):
            raise FdbError(f"{name}: los field_id no son una permutación de 0..{len(cols) - 1}")
        descs = self._format(rel.id, rel.format)
        if len(descs) != len(cols):
            raise FdbError(f"{name}: {len(cols)} columnas en el catálogo y {len(descs)} en el formato")
        return rel, cols, descs

    # ── decodificación de valores ────────────────────────────────────────────────────────────

    def _value(self, rec: bytes, f: _Desc):
        end = f.offset + f.length
        if f.offset < 0 or f.length < 0 or end > len(rec):
            raise FdbError(f"columna fuera del registro ({f.offset}+{f.length} > {len(rec)})")
        b = rec[f.offset : end]
        if len(b) < _MIN_LENGTH.get(f.dtype, 0):
            raise FdbError(f"columna de {len(b)} bytes es menor que el tipo {f.dtype}")
        t = f.dtype
        if t in (_DT_SHORT, _DT_LONG, _DT_INT64):
            if f.scale > 0 or f.scale < -18:
                raise FdbError(f"escala {f.scale} no soportada")
            v = struct.unpack_from({_DT_SHORT: "<h", _DT_LONG: "<i", _DT_INT64: "<q"}[t], b)[0]
            return v if f.scale == 0 else Decimal(v).scaleb(f.scale)  # exacto: 165.0000, no 165.0
        if t == _DT_TEXT:
            return decode_text(b).rstrip(" ")
        if t == _DT_VARYING:
            n = _u16(b, 0)
            if 2 + n > len(b):
                raise FdbError("VARCHAR con longitud inválida")
            return decode_text(b[2 : 2 + n])
        if t == _DT_REAL:
            return struct.unpack_from("<f", b)[0]
        if t == _DT_DOUBLE:
            return struct.unpack_from("<d", b)[0]
        if t == _DT_DATE:
            return _EPOCH + timedelta(days=struct.unpack_from("<i", b)[0])
        if t == _DT_TIME:
            return _time(_u32(b, 0))
        if t == _DT_TIMESTAMP:
            return datetime.combine(_EPOCH + timedelta(days=struct.unpack_from("<i", b)[0]), _time(_u32(b, 4)))
        if t == _DT_BLOB:
            if _u32(b, 0) == 0 and _u32(b, 4) == 0:
                return None
            data = self._read_blob(b)
            if f.sub_type == 1:  # texto: bytes WIN1252
                return decode_text(data)
            try:  # binario: si es UTF-8 válido se trata como texto; si no, se entregan los bytes tal cual
                return data.decode("utf-8")
            except UnicodeDecodeError:
                return data
        raise FdbError(f"tipo {t} no soportado")

    # ── interfaz compatible con FirebirdSource ───────────────────────────────────────────────

    def connect(self) -> FdbFile:
        return self

    @_guarded
    def list_tables(self) -> list[str]:
        return sorted(r.name for r in self.relations() if not r.system)

    @_guarded
    def describe_table(self, table: str) -> list[dict]:
        _rel, cols, descs = self._table(table)
        domains = self._domains_not_null()
        return [
            {
                "name": c.name,
                "type": descs[c.id].type_name,
                "length": descs[c.id].length,
                "scale": descs[c.id].scale,
                "not_null": c.not_null or c.source in domains,
            }
            for c in cols
        ]

    def iter_rows(self, table: str) -> Iterator[tuple]:
        """Filas vigentes en el orden lógico de las columnas. Tipos nativos: int, Decimal exacto, float, str, date,
        datetime, time y bytes (BLOB que no es texto). Falla fuerte si una fila no se puede decodificar."""
        try:
            yield from self._iter_rows(table)
        except FdbError:
            raise
        except _CORRUPT as exc:
            raise FdbError(f"{self.path.name}: archivo dañado ({type(exc).__name__}: {exc})") from exc

    def _iter_rows(self, table: str) -> Iterator[tuple]:
        rel, cols, descs = self._table(table)
        formats_cache = {rel.format: descs}
        for rec in self._records(rel.id):
            fdescs = formats_cache.get(rec.format)
            if fdescs is None:
                fdescs = formats_cache[rec.format] = self._format(rel.id, rec.format)
            row = []
            for c in cols:
                # Una fila escrita con un formato viejo puede tener menos columnas: las que faltan son NULL.
                if c.id >= len(fdescs) or c.id // 8 >= len(rec.data) or rec.data[c.id // 8] >> (c.id % 8) & 1:
                    row.append(None)
                else:
                    row.append(self._value(rec.data, fdescs[c.id]))
            yield tuple(row)

    @_guarded
    def read_table(self, table: str) -> tuple[list[str], list[tuple]]:
        cols = [c["name"] for c in self.describe_table(table)]
        return cols, list(self.iter_rows(table))

    @_guarded
    def row_count(self, table: str) -> int:
        rel = next((r for r in self.relations() if r.name == table and not r.system), None)
        if rel is None:
            raise FdbError(f"La tabla {table!r} no existe en el archivo.")
        return sum(1 for _ in self._records(rel.id, decode=False))

    # ── catálogo adicional (claves, generadores) ─────────────────────────────────────────────

    @_guarded
    def primary_keys(self) -> dict[str, list[str]]:
        index_of: dict[str, str] = {}
        for r in self._records(_REL_CONSTRAINTS):
            d = r.data
            if len(d) < _CON["index"] + _NAME_LEN:
                continue
            if decode_text(d[_CON["type"] : _CON["type"] + 11]).strip() == "PRIMARY KEY":
                index_of[_name(d[_CON["relation"] : _CON["relation"] + _NAME_LEN])] = _name(
                    d[_CON["index"] : _CON["index"] + _NAME_LEN]
                )
        segments: dict[str, list[tuple[int, str]]] = {}
        for r in self._records(_REL_INDEX_SEGMENTS):
            d = r.data
            if len(d) >= _SEG["position"] + 2:
                segments.setdefault(_name(d[_SEG["index"] : _SEG["index"] + _NAME_LEN]), []).append(
                    (_u16(d, _SEG["position"]), _name(d[_SEG["field"] : _SEG["field"] + _NAME_LEN]))
                )
        return {t: [f for _p, f in sorted(segments.get(idx, []))] for t, idx in index_of.items()}

    @_guarded
    def generators(self) -> list[Generator]:
        """Valor actual de cada generador (el último entregado). Imprescindible para no repetir IDs."""
        per_page = (self.page_size - _GEN_PAGE_HEADER) // 8
        out = []
        for r in self._records(_REL_GENERATORS):
            d = r.data
            if len(d) < _GEN["system"] + 2:
                continue
            name, gid = _name(d[_GEN["name"] : _GEN["name"] + _NAME_LEN]), _u16(d, _GEN["id"])
            pg = self._generator_pages.get(gid // per_page)
            if pg is None:
                raise FdbError(f"generador {name}: sin página de valores (id {gid})")
            value = struct.unpack_from("<q", self._mv, pg * self.page_size + _GEN_PAGE_HEADER + 8 * (gid % per_page))[0]
            out.append(Generator(name, gid, _u16(d, _GEN["system"]) != 0, value))
        return sorted(out, key=lambda g: g.name)


def _time(units: int) -> time:
    """Unidades de 1/10 000 s desde la medianoche."""
    seconds, frac = divmod(units, 10000)
    if seconds >= 86400:
        raise FdbError(f"hora fuera de rango ({units})")
    return time(seconds // 3600, seconds // 60 % 60, seconds % 60, frac * 100)
