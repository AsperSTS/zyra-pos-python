"""El contrato de datos entre capas.

La regla que estas pruebas vigilan: **todo lo que entra o sale de un servicio
sobrevive una ida y vuelta a JSON.** Es lo que permite que exponer el backend
para un celular, una segunda caja o una UI en Flutter sea escribir un adaptador
y no reescribir la lógica.

`test_todos_los_dto_sobreviven_json` descubre los DTOs por reflexión, así que
un DTO nuevo queda cubierto sin tocar este archivo — y si alguien mete un tipo
que no viaja, falla aquí.

Ver docs/DECISION_FLUTTER.md.
"""

from __future__ import annotations

import datetime as _dt
import importlib
import inspect
import json
import pkgutil
from dataclasses import dataclass, fields, is_dataclass
from typing import get_args, get_type_hints

import pytest

from zyra.core.serialization import Serializable, round_trips, to_json_list

# ── Descubrimiento ───────────────────────────────────────────────────────


def _all_dtos() -> list[type]:
    """Todos los `Serializable` declarados en `zyra.services`."""
    import zyra.services

    found: list[type] = []
    for module_info in pkgutil.iter_modules(zyra.services.__path__):
        module = importlib.import_module(f"zyra.services.{module_info.name}")
        for _name, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, Serializable)
                and obj is not Serializable
                and is_dataclass(obj)
                and obj.__module__ == module.__name__
            ):
                found.append(obj)
    return found


def _sample(annotation) -> object:
    """Un valor de ejemplo para un campo, según su anotación.

    **Las listas se llenan.** Una lista vacía hacía pasar la prueba aunque los
    DTOs anidados no se reconstruyeran — que fue exactamente el bug que se
    escapó: `Cart.lines` volvía como diccionarios en vez de `CartLine`.
    """
    args = get_args(annotation)
    if args and type(None) in args:
        concreto = [arg for arg in args if arg is not type(None)]
        if len(concreto) == 1:
            return _sample(concreto[0])

    hint = str(annotation)
    # Por tipo, no por texto: `str(datetime.date)` contiene "datetime" y los
    # campos `date` recibían un `datetime`, escondiendo el mismo bug en el
    # decodificador.
    if annotation is _dt.datetime or hint.endswith("datetime"):
        return _dt.datetime(2026, 8, 10, 9, 30, 15)
    if annotation is _dt.date or hint.endswith("date"):
        return _dt.date(2026, 8, 10)
    if hint.startswith("tuple"):
        return ("A", "B")
    if hint.startswith("dict"):
        return {"a": 1}
    if hint.startswith("list"):
        args = get_args(annotation)
        inner = args[0] if args else None
        if inner is not None and is_dataclass(inner) and issubclass(inner, Serializable):
            return [_build(inner)]
        return ["A", "B"]
    if "bool" in hint:
        return True
    if "float" in hint:
        return 12.5
    if "int" in hint:
        return 7
    return "TEXTO"


def _build(cls: type) -> object:
    """Instancia de ejemplo con todos los campos llenos.

    Resuelve las anotaciones a tipos reales: con `from __future__ import
    annotations` llegan como texto y no se puede saber qué lleva una lista.
    """
    hints = get_type_hints(cls)
    return cls(**{f.name: _sample(hints.get(f.name, f.type)) for f in fields(cls)})


def test_se_descubren_los_dto():
    """Si esto falla, el descubrimiento se rompió y las demás no prueban nada."""
    dtos = _all_dtos()

    assert len(dtos) >= 8, f"sólo se encontraron {len(dtos)} DTOs"
    nombres = {d.__name__ for d in dtos}
    assert {"ProductRow", "LoanRow", "SaleResult", "AuditRow"} <= nombres


@pytest.mark.parametrize("dto", _all_dtos(), ids=lambda d: d.__name__)
def test_todos_los_dto_sobreviven_json(dto):
    """La regla del contrato, aplicada a cada DTO que exista."""
    instancia = _build(dto)

    assert round_trips(instancia), (
        f"{dto.__name__} no sobrevive la ida y vuelta a JSON. "
        "Revisa si algún campo usa un tipo que JSON no entiende."
    )


@pytest.mark.parametrize("dto", _all_dtos(), ids=lambda d: d.__name__)
def test_todos_los_dto_producen_json_valido(dto):
    """`to_json()` tiene que dar algo que otro lenguaje pueda leer."""
    crudo = _build(dto).to_json()

    datos = json.loads(crudo)
    assert isinstance(datos, dict)


# ── Comportamiento del formato ───────────────────────────────────────────


def test_las_fechas_viajan_en_iso_8601():
    """Nunca un número: el timestamp pierde la zona y corre las fechas un día."""
    from zyra.services.audit_service import AuditRow

    fila = AuditRow(
        id=1,
        date=_dt.datetime(2026, 8, 10, 14, 30),
        action="venta.cobrar",
        action_label="Cobró una venta",
        user_name="ADMIN",
        detail="",
        target_type="venta",
        target_id=9,
        sensitive=False,
    )

    assert fila.to_dict()["date"] == "2026-08-10T14:30:00"


def test_las_tuplas_vuelven_como_tuplas():
    """Los DTOs son frozen; una lista adentro los haría no hasheables."""
    from zyra.services.catalog_service import ProductRow

    fila = _build(ProductRow)
    restaurada = ProductRow.from_dict(fila.to_dict())

    assert isinstance(restaurada.extra_barcodes, tuple)


def test_se_ignoran_las_claves_desconocidas():
    """Que el celular con versión vieja pueda leer datos de la caja nueva."""
    from zyra.services.auth_service import Session

    datos = Session(user_id=1, name="ADMIN", role="admin").to_dict()
    datos["campo_del_futuro"] = "algo"

    sesion = Session.from_dict(datos)

    assert sesion.name == "ADMIN"


def test_una_lista_de_dto_se_serializa_junta():
    """Lo que devolvería un endpoint de listado."""
    from zyra.services.catalog_service import ProductRow

    crudo = to_json_list([_build(ProductRow), _build(ProductRow)])

    datos = json.loads(crudo)
    assert len(datos) == 2
    assert all(isinstance(item, dict) for item in datos)


def test_las_propiedades_calculadas_no_viajan():
    """El otro lado las recalcula; duplicarlas sería tener la regla en dos idiomas."""
    from zyra.services.catalog_service import ProductRow

    datos = _build(ProductRow).to_dict()

    assert "margin_pct" not in datos
    assert "display_code" not in datos


def test_un_dto_con_un_tipo_que_no_viaja_falla():
    """La prueba tiene que ser capaz de detectar el problema que vigila."""

    class NoSerializable:
        pass

    @dataclass(frozen=True)
    class Malo(Serializable):
        valor: object

    assert not round_trips(Malo(valor=NoSerializable()))
