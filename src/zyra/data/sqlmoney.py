"""Aritmética de dinero y cantidades dentro de SQL, con la escala correcta.

Las columnas `Money` (centavos) y `Quantity` (milésimas) no se pueden multiplicar entre sí ni por un `float` directamente
(`zyra.data.types` lo impide). Estos helpers hacen la cuenta en enteros y devuelven una expresión ya tipada, de modo que
`func.sum(...)` entrega pesos.
"""

from __future__ import annotations

from sqlalchemy import Float, Integer, cast, func, type_coerce

from zyra.data.types import Money


def line_amount(unit_price, quantity):
    """`precio × cantidad` en centavos, con enteros y redondeo comercial: igual que `zyra.core.money.line_cents`.

    `unit_price` es una columna Money y `quantity` una Quantity. Se hace `(precio × cantidad + 500) / 1000` en aritmética
    entera de SQLite (la división de dos enteros trunca; los importes de línea de venta no son negativos). Devuelve una
    expresión Money, así que `func.sum(...)` entrega pesos.
    """
    price, qty = cast(unit_price, Integer), cast(quantity, Integer)  # enteros planos: el 500 no se interpreta como pesos
    return type_coerce((price * qty + 500).op("/", precedence=8, return_type=Integer)(1000), Money)


def scale(amount, factor):
    """Dinero × un factor adimensional (un prorrateo, un porcentaje). Devuelve una expresión Money (centavos, sin redondear)."""
    return type_coerce(cast(amount, Float).op("*")(factor), Money)


def ratio(numerator, denominator):
    """Razón sin unidades entre dos importes. Devuelve un Float y no divide entre cero (devuelve NULL)."""
    return cast(numerator, Float).op("/")(func.nullif(cast(denominator, Float), 0.0))
