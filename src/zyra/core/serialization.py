"""Contrato de datos entre capas.

**La regla:** todo lo que entra o sale de un servicio tiene que sobrevivir una
ida y vuelta a JSON. Nada de instancias ORM, nada de objetos de Qt, nada de
tipos que sólo Python entienda cruzando la frontera.

Esa regla no es estética. Es lo que permite que, el día que haga falta hablar
con la app desde fuera del proceso —un celular, una segunda caja, una UI en
Flutter— sea escribir un adaptador de doscientas líneas en vez de reescribir la
lógica del negocio:

```python
@app.get("/productos/{codigo}")
def buscar(codigo: str):
    return catalog_service.find_by_code(codigo).to_dict()
```

Ver [docs/DECISION_FLUTTER.md](../../../docs/DECISION_FLUTTER.md) para el
razonamiento completo.

Está verificado por `tests/test_serialization.py`, que recorre todos los DTOs y
falla si alguno no sobrevive el viaje. No es una buena intención escrita en un
comentario.
"""

from __future__ import annotations

import datetime as _dt
import json
from dataclasses import asdict, fields, is_dataclass
from enum import Enum
from typing import Any, TypeVar, get_args, get_origin

T = TypeVar("T", bound="Serializable")

#: Formato de fecha en el contrato: ISO 8601. Es lo que Dart, JavaScript y
#: Python leen sin ambigüedad. Nunca un timestamp numérico: la zona horaria se
#: pierde y las fechas del negocio se corren un día.
DATE_FORMAT = "iso"


class Serializable:
    """Mixin para los DTOs de los servicios.

    Se usa junto a `@dataclass`:

    ```python
    @dataclass(frozen=True)
    class ProductRow(Serializable):
        id: int
        name: str
    ```

    Las `@property` no viajan: son cálculos derivados que el otro lado puede
    rehacer. Meterlas duplicaría la lógica en dos idiomas.
    """

    def to_dict(self) -> dict[str, Any]:
        """Diccionario con sólo tipos que JSON entiende."""
        if not is_dataclass(self):
            raise TypeError(
                f"{type(self).__name__} usa Serializable pero no es un dataclass."
            )
        return {key: _encode(value) for key, value in asdict(self).items()}

    def to_json(self, indent: int | None = None) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls: type[T], data: dict[str, Any]) -> T:
        """Reconstruye el DTO. Ignora claves que no conoce.

        Ignorarlas a propósito: permite que una versión vieja lea datos de una
        nueva sin reventar, que es lo que pasa cuando el celular no se
        actualizó al mismo tiempo que la caja.
        """
        if not is_dataclass(cls):
            raise TypeError(f"{cls.__name__} usa Serializable pero no es un dataclass.")

        # `get_type_hints`, no `field.type`: con `from __future__ import
        # annotations` (que usa todo el proyecto) las anotaciones llegan como
        # texto — `"list[CartLine]"` en vez de la clase. Sin resolverlas, un DTO
        # anidado se reconstruía como diccionario y reventaba al primer uso.
        hints = _resolved_hints(cls)

        kwargs: dict[str, Any] = {}
        for field in fields(cls):
            if field.name not in data:
                continue
            kwargs[field.name] = _decode(data[field.name], hints.get(field.name, field.type))
        return cls(**kwargs)

    @classmethod
    def from_json(cls: type[T], raw: str) -> T:
        return cls.from_dict(json.loads(raw))


_HINT_CACHE: dict[type, dict[str, Any]] = {}


def _resolved_hints(cls: type) -> dict[str, Any]:
    """Anotaciones de `cls` como tipos reales, no como texto.

    Se cachea porque `get_type_hints` importa y evalúa el módulo entero, y
    `from_dict` se llama una vez por fila al deserializar una lista larga.
    """
    cached = _HINT_CACHE.get(cls)
    if cached is not None:
        return cached

    try:
        from typing import get_type_hints

        hints = get_type_hints(cls)
    except Exception:
        # Una anotación que no se puede resolver no debe impedir deserializar
        # el resto; se cae al comportamiento por texto.
        hints = {}

    _HINT_CACHE[cls] = hints
    return hints


def _encode(value: Any) -> Any:
    """Convierte un valor de Python a algo que JSON acepta."""
    if isinstance(value, _dt.datetime):
        return value.isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _encode(v) for k, v in value.items()}
    # Las tuplas se vuelven listas: JSON no distingue, y al reconstruir se
    # respeta lo que diga la anotación del campo.
    if isinstance(value, (list, tuple, set)):
        return [_encode(item) for item in value]
    if isinstance(value, Serializable):
        return value.to_dict()
    return value


def _decode(value: Any, annotation: Any) -> Any:
    """Reconstruye un valor según la anotación del campo."""
    if value is None:
        return None

    # `Metric | None` (y `Optional[Metric]`): se decide con el tipo que no es
    # None. Sin esto, un DTO anidado opcional volvía como diccionario — pasó
    # con `DashboardData.profit`.
    args = get_args(annotation)
    if args and type(None) in args:
        concrete = [arg for arg in args if arg is not type(None)]
        if len(concrete) == 1:
            return _decode(value, concrete[0])

    hint = str(annotation)

    # Por tipo real primero: `str(datetime.date)` es "<class 'datetime.date'>",
    # que *contiene* "datetime", y un `date` volvía como `datetime` a medianoche.
    if isinstance(value, str):
        if annotation is _dt.datetime:
            return _dt.datetime.fromisoformat(value)
        if annotation is _dt.date:
            return _dt.date.fromisoformat(value)
        # Respaldo para anotaciones que no se pudieron resolver (texto).
        if hint.endswith("datetime"):
            return _dt.datetime.fromisoformat(value)
        if hint.endswith("date"):
            return _dt.date.fromisoformat(value)

    # `tuple[str, ...]` tiene que volver tupla, no lista: los DTOs son
    # `frozen=True` y una lista dentro los haría no hasheables.
    origin = get_origin(annotation)
    if origin is tuple or hint.startswith("tuple"):
        return tuple(value)
    if (origin is list or hint.startswith("list")) and isinstance(value, list):
        args = get_args(annotation)
        if args and is_dataclass(args[0]) and issubclass(args[0], Serializable):
            return [args[0].from_dict(item) for item in value]
        return list(value)

    if is_dataclass(annotation) and isinstance(value, dict):
        if issubclass(annotation, Serializable):
            return annotation.from_dict(value)

    return value


def to_json_list(items: list[Serializable], indent: int | None = None) -> str:
    """Serializa una lista de DTOs. Lo que devolvería un endpoint de listado."""
    return json.dumps(
        [item.to_dict() for item in items], ensure_ascii=False, indent=indent
    )


def round_trips(instance: Serializable) -> bool:
    """¿Este DTO sobrevive ida y vuelta idéntico?

    Lo usa la prueba que vigila el contrato.
    """
    try:
        restored = type(instance).from_dict(instance.to_dict())
    except Exception:
        return False
    return restored == instance
