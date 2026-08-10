"""Mapeo entre el esquema de Eleventa y el de Zyra.

No hay un esquema oficial publicado de Eleventa, y cambia entre versiones. En
vez de asumir nombres, aquí se declaran *candidatos* y el resolvedor busca cuál
existe en el staging. Lo que resuelva se guarda en un perfil JSON
(`perfil_eleventa.json`) que se puede corregir a mano y volver a usar: la
segunda migración ya no adivina nada.

Flujo:
    zyra-migrate introspect   -> ves las tablas reales
    zyra-migrate profile      -> genera el perfil con lo que pudo resolver
    (editas el JSON si hace falta)
    zyra-migrate load         -> carga usando el perfil
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

#: Candidatos de nombre de tabla, en orden de preferencia. Se comparan sin
#: distinguir mayúsculas ni acentos.
TABLE_CANDIDATES: dict[str, list[str]] = {
    "products": ["PRODUCTOS", "ARTICULOS", "PRODUCTO", "INVENTARIO", "ITEMS"],
    "categories": ["CATEGORIAS", "DEPARTAMENTOS", "LINEAS", "FAMILIAS", "CATEGORIA"],
    "customers": ["CLIENTES", "CLIENTE", "CUSTOMERS"],
    "sales": ["VENTAS", "VENTA", "TICKETS", "FACTURAS"],
    "sale_items": [
        "DETALLEVENTA",
        "DETALLE_VENTA",
        "DETALLEVENTAS",
        "VENTASDETALLE",
        "PARTIDAS",
        "RENGLONES",
    ],
    "loans": ["CREDITOS", "FIADOS", "ABONOS_CLIENTES", "CUENTASPORCOBRAR"],
    "loan_payments": ["ABONOS", "PAGOS", "ABONOSCLIENTES"],
    "expenses": ["GASTOS", "EGRESOS", "RETIROS"],
}

#: Candidatos de columna por entidad destino.
COLUMN_CANDIDATES: dict[str, dict[str, list[str]]] = {
    "products": {
        "external_id": ["ID", "IDPRODUCTO", "CLAVE", "ID_PRODUCTO", "CODIGO"],
        "barcode": ["CODIGO", "CODIGOBARRAS", "CODIGO_BARRAS", "CLAVE", "SKU"],
        "name": ["DESCRIPCION", "NOMBRE", "DESCRIPCIONCORTA", "PRODUCTO"],
        "description": ["DESCRIPCIONLARGA", "OBSERVACIONES", "NOTAS", "DETALLE"],
        "cost_price": ["COSTO", "PRECIOCOSTO", "PRECIO_COSTO", "ULTIMOCOSTO"],
        "sale_price": ["PRECIO", "PRECIOVENTA", "PRECIO_VENTA", "PRECIO1"],
        "stock": ["EXISTENCIA", "EXISTENCIAS", "STOCK", "CANTIDAD"],
        "stock_min": ["MINIMO", "EXISTENCIAMINIMA", "STOCKMINIMO", "MIN"],
        "category_ref": ["IDCATEGORIA", "IDDEPARTAMENTO", "CATEGORIA", "DEPARTAMENTO"],
        "active": ["ACTIVO", "ESTATUS", "HABILITADO", "BAJA"],
    },
    "categories": {
        "external_id": ["ID", "IDCATEGORIA", "IDDEPARTAMENTO", "CLAVE"],
        "name": ["NOMBRE", "DESCRIPCION", "CATEGORIA", "DEPARTAMENTO"],
    },
    "customers": {
        "external_id": ["ID", "IDCLIENTE", "CLAVE", "CODIGO"],
        "name": ["NOMBRE", "RAZONSOCIAL", "CLIENTE", "NOMBRECOMPLETO"],
        "phone": ["TELEFONO", "TEL", "CELULAR", "MOVIL"],
        "email": ["EMAIL", "CORREO", "MAIL"],
        "notes": ["OBSERVACIONES", "NOTAS", "COMENTARIOS"],
        "credit_limit": ["LIMITECREDITO", "LIMITE_CREDITO", "CREDITOMAXIMO"],
    },
    "sales": {
        "external_id": ["ID", "IDVENTA", "FOLIO", "TICKET", "NUMERO"],
        "date": ["FECHA", "FECHAHORA", "FECHA_VENTA", "TIMESTAMP"],
        "total": ["TOTAL", "IMPORTE", "MONTO", "GRANTOTAL"],
        "payment": ["PAGO", "PAGOCON", "RECIBIDO", "EFECTIVO"],
        "change": ["CAMBIO", "VUELTO"],
        "payment_method": ["FORMAPAGO", "TIPOPAGO", "METODOPAGO", "FORMA_PAGO"],
        "customer_ref": ["IDCLIENTE", "CLIENTE", "ID_CLIENTE"],
        "notes": ["OBSERVACIONES", "NOTAS", "COMENTARIOS"],
    },
    "sale_items": {
        "external_id": ["ID", "IDDETALLE", "IDPARTIDA"],
        "sale_ref": ["IDVENTA", "FOLIO", "TICKET", "ID_VENTA", "VENTA"],
        "product_ref": ["IDPRODUCTO", "CODIGO", "CLAVE", "ID_PRODUCTO", "PRODUCTO"],
        "quantity": ["CANTIDAD", "CANT", "QTY"],
        "unit_price": ["PRECIO", "PRECIOUNITARIO", "PRECIO_UNITARIO"],
        "unit_cost": ["COSTO", "COSTOUNITARIO", "PRECIOCOSTO"],
        "subtotal": ["SUBTOTAL", "IMPORTE", "TOTAL"],
    },
    "loans": {
        "external_id": ["ID", "IDCREDITO", "FOLIO"],
        "customer_ref": ["IDCLIENTE", "CLIENTE", "ID_CLIENTE"],
        "customer_name": ["NOMBRE", "CLIENTE", "NOMBRECLIENTE"],
        "amount": ["MONTO", "IMPORTE", "TOTAL", "SALDO"],
        "amount_paid": ["ABONADO", "PAGADO", "TOTALABONOS"],
        "date_issued": ["FECHA", "FECHAALTA", "FECHA_CREDITO"],
        "date_paid": ["FECHAPAGO", "FECHALIQUIDACION"],
        "is_paid": ["PAGADO", "LIQUIDADO", "ESTATUS"],
        "notes": ["OBSERVACIONES", "NOTAS", "CONCEPTO"],
    },
    "expenses": {
        "external_id": ["ID", "IDGASTO", "FOLIO"],
        "date": ["FECHA", "FECHAHORA"],
        "description": ["CONCEPTO", "DESCRIPCION", "MOTIVO"],
        "amount": ["MONTO", "IMPORTE", "TOTAL", "CANTIDAD"],
        "category": ["CATEGORIA", "TIPO", "CLASIFICACION"],
    },
}

#: Entidades que deben cargarse en este orden: las referencias dependen de él.
LOAD_ORDER = [
    "categories",
    "products",
    "customers",
    "sales",
    "sale_items",
    "loans",
    "expenses",
]


@dataclass
class EntityMap:
    """Cómo llenar una entidad de Zyra desde una tabla del staging."""

    source_table: str = ""
    columns: dict[str, str] = field(default_factory=dict)
    #: Columnas del origen que no se mapearon. Informativo, para revisar.
    unmapped: list[str] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return bool(self.source_table)


@dataclass
class Profile:
    """Perfil completo de migración, serializable a JSON."""

    entities: dict[str, EntityMap] = field(default_factory=dict)
    notes: str = (
        "Revisa 'source_table' y 'columns' de cada entidad. "
        "Deja source_table vacío para omitir una entidad."
    )

    def to_json(self, path: str | Path) -> None:
        payload = {
            "notes": self.notes,
            "entities": {
                name: asdict(entity) for name, entity in self.entities.items()
            },
        }
        Path(path).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    @classmethod
    def from_json(cls, path: str | Path) -> Profile:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        entities = {
            name: EntityMap(
                source_table=data.get("source_table", ""),
                columns=data.get("columns", {}),
                unmapped=data.get("unmapped", []),
            )
            for name, data in raw.get("entities", {}).items()
        }
        return cls(entities=entities, notes=raw.get("notes", ""))


def _normalize(name: str) -> str:
    """Compara ignorando mayúsculas, acentos, espacios y guiones bajos."""
    table = str.maketrans("ÁÉÍÓÚÜÑáéíóúüñ", "AEIOUUNAEIOUUN")
    return name.strip().upper().translate(table).replace("_", "").replace(" ", "")


def _best_match(candidates: list[str], available: list[str]) -> str:
    """Primero coincidencia exacta normalizada; luego 'contiene'."""
    normalized = {_normalize(name): name for name in available}
    for candidate in candidates:
        key = _normalize(candidate)
        if key in normalized:
            return normalized[key]
    for candidate in candidates:
        key = _normalize(candidate)
        for norm_name, original in normalized.items():
            if key and (key in norm_name or norm_name in key):
                return original
    return ""


def build_profile(staging) -> Profile:
    """Resuelve el perfil contra las tablas reales del staging."""
    available_tables = staging.table_names()
    profile = Profile()

    for entity in LOAD_ORDER:
        table = _best_match(TABLE_CANDIDATES.get(entity, []), available_tables)
        entity_map = EntityMap(source_table=table)

        if table:
            available_columns = staging.columns(table)
            used: set[str] = set()
            for target, candidates in COLUMN_CANDIDATES.get(entity, {}).items():
                match = _best_match(candidates, available_columns)
                if match and match not in used:
                    entity_map.columns[target] = match
                    used.add(match)
            entity_map.unmapped = [c for c in available_columns if c not in used]

        profile.entities[entity] = entity_map

    return profile
