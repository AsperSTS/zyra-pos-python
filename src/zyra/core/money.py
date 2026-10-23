"""Dinero y cantidades exactas.

En la base de datos el dinero vive en **centavos enteros** y las cantidades en **milésimas enteras** (12.50 pesos = 1250;
1.5 kg = 1500). Un `float` no puede representar 0.1 ni 1.15 y los errores se acumulan al sumar miles de ventas; un entero
no. Este módulo es el único lugar donde se convierte entre pesos/unidades (lo que ve el usuario y la mayor parte del
código) y centavos/milésimas (lo que se guarda).

Reglas:

* Redondeo **comercial** (la mitad hacia arriba, 3.5 centavos → 4), hecho con `Decimal` para que 1.15 sea 115 y no 114.
* Nada que no sea un número finito entra: `nan`, `inf` o un texto producen `ValueError`, no un dato corrupto.
* El importe de una línea (`precio × cantidad`) se redondea **a centavos por línea**, y el total de una venta es la
  suma de esas líneas ya redondeadas. Así lo que se imprime y lo que se suma coinciden siempre.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTS = 100
MILLIS = 1000


def _exact(value) -> Decimal:
    """Número → Decimal sin pasar por la representación binaria (str(0.1) = '0.1', no 0.1000000000000000055…)."""
    if isinstance(value, bool):
        raise ValueError(f"No es un número: {value!r}")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Número no finito: {value!r}")
        number = Decimal(repr(value))
    else:
        raise ValueError(f"No es un número: {value!r}")
    if not number.is_finite():
        raise ValueError(f"Número no finito: {value!r}")
    return number


def _scaled(value, factor: int) -> int:
    try:
        return int((_exact(value) * factor).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except InvalidOperation as exc:  # desbordamiento del contexto de Decimal
        raise ValueError(f"Valor fuera de rango: {value!r}") from exc


def to_cents(pesos) -> int:
    """Pesos (float, Decimal o int) → centavos enteros, redondeo comercial."""
    return _scaled(pesos, CENTS)


def from_cents(cents) -> float:
    """Centavos → pesos. Ida y vuelta exacta: `to_cents(from_cents(n)) == n`."""
    return cents / CENTS


def to_milli(quantity) -> int:
    """Cantidad (float, Decimal o int) → milésimas enteras, redondeo comercial."""
    return _scaled(quantity, MILLIS)


def from_milli(milli) -> float:
    return milli / MILLIS


def line_cents(unit_price_cents: int, quantity_milli: int) -> int:
    """Importe de una línea en centavos: `precio × cantidad`, con enteros y redondeo comercial (simétrico en negativos)."""
    product = unit_price_cents * quantity_milli
    half = MILLIS // 2
    return (product + half) // MILLIS if product >= 0 else -((-product + half) // MILLIS)


def line_pesos(unit_price, quantity) -> float:
    """Importe de una línea en pesos, calculado en centavos enteros."""
    return from_cents(line_cents(to_cents(unit_price), to_milli(quantity)))


def sum_pesos(*amounts) -> float:
    """Suma de importes en pesos hecha en centavos enteros (sin acumular error de coma flotante)."""
    return from_cents(sum(to_cents(a) for a in amounts))


def diff_pesos(a, b) -> float:
    """`a - b` en pesos, hecho en centavos enteros (0.3 - 0.1 da 0.2 exacto, no 0.19999999999999998)."""
    return from_cents(to_cents(a) - to_cents(b))


def split_pesos(total, count: int) -> list[float]:
    """Reparte `total` en `count` pagos en centavos exactos; la suma es EXACTAMENTE `total`.

    Cada pago es el total entre `count` redondeado (la mitad hacia arriba) y el último absorbe el residuo, así 1,000 entre 3
    da 333.33, 333.33 y 333.34. Si redondear hacia arriba dejara al último en negativo (0.05 entre 10), se redondea hacia abajo.
    """
    cents = to_cents(total)
    if count < 1 or cents < 0:
        raise ValueError("No se puede repartir en menos de un pago ni un total negativo.")
    base = (cents * 2 + count) // (2 * count)
    if cents - base * (count - 1) < 0:
        base = cents // count
    parts = [base] * (count - 1) + [cents - base * (count - 1)]
    return [from_cents(p) for p in parts]
