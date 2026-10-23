"""Descuentos: un porcentaje o un monto, sobre una línea o sobre todo el carrito.

Todo se calcula en centavos enteros (ver `core.money`). Un descuento nunca deja un importe negativo ni en cero: regalar
algo no es un descuento, es otra operación que Zyra no maneja todavía.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from zyra.core.money import from_cents, to_cents
from zyra.core.serialization import Serializable

PERCENT = "pct"
AMOUNT = "amount"


class DiscountError(ValueError):
    """El descuento no es válido."""


@dataclass(frozen=True)
class Discount(Serializable):
    kind: str  # PERCENT o AMOUNT
    value: float  # % (0-100, exclusivo del 0) o pesos

    def __post_init__(self) -> None:
        if self.kind not in (PERCENT, AMOUNT):
            raise DiscountError("El tipo de descuento no es válido.")
        if not isinstance(self.value, (int, float)) or isinstance(self.value, bool) or not math.isfinite(self.value):
            raise DiscountError("El descuento no es un número válido.")
        if self.value <= 0:
            raise DiscountError("El descuento debe ser mayor que cero.")
        if self.kind == PERCENT and self.value >= 100:
            raise DiscountError("Un descuento del 100 % o más deja la venta en cero.")

    @property
    def label(self) -> str:
        return f"{self.value:g}%" if self.kind == PERCENT else f"${self.value:,.2f}"

    def cents_off(self, base_cents: int) -> int:
        """Cuántos centavos quita de `base_cents`. Lanza `DiscountError` si quitaría todo o más."""
        if self.kind == PERCENT:
            off = int((Decimal(base_cents) * Decimal(repr(float(self.value))) / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        else:
            off = to_cents(self.value)
        if off >= base_cents:
            raise DiscountError(f"El descuento ({from_cents(off):,.2f}) no puede ser igual o mayor al importe ({from_cents(base_cents):,.2f}).")
        return off


def allocate(total_off: int, bases: list[int]) -> list[int]:
    """Reparte `total_off` centavos entre importes `bases` en proporción a cada uno, sin perder ni inventar un centavo.

    Método del resto mayor: cada quien recibe la parte entera de su proporción y los centavos sobrantes van, de uno en
    uno, a quienes tienen el resto más grande (a igualdad, al primero). La suma del reparto es exactamente `total_off`.
    """
    whole = sum(bases)
    if total_off < 0 or total_off > whole or not bases or whole <= 0:
        raise DiscountError("El reparto del descuento no es posible.")
    shares = [total_off * b // whole for b in bases]
    remainders = [total_off * b % whole for b in bases]
    left = total_off - sum(shares)
    for i in sorted(range(len(bases)), key=lambda k: (-remainders[k], k))[:left]:
        shares[i] += 1
    return shares
