"""Tipos de columna para dinero y cantidades exactas.

`Money` guarda **centavos enteros** y `Quantity` **milésimas enteras**, pero hacia el código se comportan como pesos y
unidades (`float`), así que el resto de Zyra sigue escribiendo `sale.total == 150.0`. Lo que cambia es lo que hay en el
archivo: 1250, no 12.5. Así `SUM(total)` en la base es una suma de enteros, exacta.

La conversión usa `zyra.core.money` (redondeo comercial con `Decimal`; rechaza `nan`, `inf` y textos).

## Trampas de SQL que estos tipos NO esconden (por eso hay avisos)

* `Money * Quantity` y `Money * float` multiplican *escalas* (centavos × milésimas): el resultado sale con la escala
  equivocada y **sin error**. Usa `zyra.data.sqlmoney.line_amount()` y `scale()`. Aquí esas operaciones lanzan
  `TypeError` al armar la consulta para que un descuido sea ruidoso y no una cifra falsa.
* `Money + Money`, `Money - Money`, `SUM`, `COALESCE` y las comparaciones sí son seguras: conservan el tipo.
* `Money / Money` es una razón sin unidades: SQLAlchemy 2.0 la hace en coma flotante (no entera).
"""

from __future__ import annotations

from sqlalchemy import Integer
from sqlalchemy.sql import operators
from sqlalchemy.types import TypeDecorator

from zyra.core.money import CENTS, MILLIS, to_cents, to_milli


class _Exact(TypeDecorator):
    """Entero en la base, número en el código. Subclases definen `_factor` y cómo convertir al guardar."""

    impl = Integer
    cache_ok = True
    _factor = 1

    def _to_int(self, value) -> int:  # pragma: no cover - lo define cada subclase
        raise NotImplementedError

    def process_bind_param(self, value, dialect):
        return None if value is None else self._to_int(value)

    def process_result_value(self, value, dialect):
        # `value` puede ser float si viene de una expresión (p. ej. un prorrateo) o de una base v1 con afinidad REAL.
        return None if value is None else value / self._factor

    class comparator_factory(TypeDecorator.Comparator):
        def operate(self, op, *other, **kwargs):
            if op in (operators.mul, operators.truediv, operators.floordiv, operators.mod) and other:
                raise TypeError(
                    "Multiplicar o dividir dinero/cantidades en SQL mezcla escalas (centavos × milésimas) y daría una "
                    "cifra equivocada sin avisar. Usa zyra.data.sqlmoney.line_amount(), scale() o ratio()."
                )
            return super().operate(op, *other, **kwargs)

        def reverse_operate(self, op, other, **kwargs):
            if op in (operators.mul, operators.truediv, operators.floordiv, operators.mod):
                raise TypeError("Multiplicar o dividir dinero/cantidades en SQL mezcla escalas. Usa zyra.data.sqlmoney.")
            return super().reverse_operate(op, other, **kwargs)


class Money(_Exact):
    """Pesos en el código, centavos enteros en la base."""

    cache_ok = True
    _factor = CENTS

    def _to_int(self, value) -> int:
        return to_cents(value)


class Quantity(_Exact):
    """Unidades en el código, milésimas enteras en la base."""

    cache_ok = True
    _factor = MILLIS

    def _to_int(self, value) -> int:
        return to_milli(value)
