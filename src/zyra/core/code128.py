"""Código de barras Code 128, sin dependencias.

Se eligió Code 128 porque **cualquier lector de caja lo lee de fábrica** y
codifica tanto los códigos internos de 4 dígitos (`5507`) como los EAN de 13
(`7501055300013`) y los códigos con letras. EAN-13 obligaría a inventar un
dígito verificador para los internos.

Este módulo sólo calcula **qué barras van**: una lista de anchos en módulos
(barra, espacio, barra, …). Dibujarlas es cosa de la interfaz; así se prueba
sin Qt y el mismo cálculo serviría para una impresora térmica o una página web.

## Cómo codifica

- Si el texto es de puros dígitos, usa el juego **C** (dos dígitos por símbolo):
  el código sale casi la mitad de ancho y cabe en etiquetas chicas. Si la
  cantidad de dígitos es impar, el último va en juego **B**.
- Si trae letras u otros signos, usa el juego **B** (ASCII imprimible).
"""

from __future__ import annotations

#: Anchos de barra/espacio de cada símbolo (valor 0–105), en módulos. Cada uno
#: suma 11. El de paro (106) suma 13 porque trae la barra final.
PATTERNS: tuple[str, ...] = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312",
    "132212", "221213", "221312", "231212", "112232", "122132", "122231", "113222",
    "123122", "123221", "223211", "221132", "221231", "213212", "223112", "312131",
    "311222", "321122", "321221", "312212", "322112", "322211", "212123", "212321",
    "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121",
    "313121", "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111", "111224",
    "111422", "121124", "121421", "141122", "141221", "112214", "112412", "122114",
    "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112",
    "421211", "212141", "214121", "412121", "111143", "111341", "131141", "114113",
    "114311", "411113", "411311", "113141", "114131", "311141", "411131", "211412",
    "211214", "211232", "2331112",
)

CODE_B = 100
START_B = 104
START_C = 105
STOP = 106

#: Zona en blanco a cada lado. Sin ella el lector confunde el borde de la
#: etiqueta con una barra y no lee.
QUIET_ZONE = 10


class BarcodeError(ValueError):
    """El texto no se puede codificar en Code 128."""


def encode(text: str) -> list[int]:
    """Valores de símbolo, con arranque, verificador y paro."""
    if not text:
        raise BarcodeError("No hay nada que codificar.")
    if any(not 32 <= ord(char) <= 126 for char in text):
        raise BarcodeError(f"El código {text!r} tiene caracteres que no caben en Code 128.")

    if text.isdigit() and len(text) >= 2:
        values = [START_C]
        even = len(text) - len(text) % 2
        values += [int(text[i : i + 2]) for i in range(0, even, 2)]
        if even < len(text):
            values += [CODE_B, ord(text[-1]) - 32]
    else:
        values = [START_B] + [ord(char) - 32 for char in text]

    checksum = (values[0] + sum(value * position for position, value in enumerate(values[1:], start=1))) % 103
    return [*values, checksum, STOP]


def modules(text: str) -> list[int]:
    """Anchos alternados empezando por una **barra**, sin contar la zona en blanco.

    El total de módulos, zona en blanco incluida, es `sum(modules) + 2 * quiet_zone`.
    """
    widths: list[int] = []
    for value in encode(text):
        widths.extend(int(digit) for digit in PATTERNS[value])
    return widths


def total_modules(text: str, quiet_zone: int = QUIET_ZONE) -> int:
    return sum(modules(text)) + 2 * quiet_zone
