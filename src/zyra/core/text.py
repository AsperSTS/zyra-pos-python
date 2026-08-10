"""Normalización de texto.

Toda la aplicación guarda el texto del catálogo en MAYÚSCULAS. La razón es
práctica: en una tiendita el mismo producto se captura como "coca cola",
"Coca Cola" y "COCA COLA" en la misma semana, y después los reportes muestran
tres productos distintos. Normalizar en un solo punto lo evita.

Los acentos **sí se conservan** en lo que se guarda ("AZÚCAR", no "AZUCAR"):
quitarlos se ve mal en un ticket. Para comparar y buscar se usa `search_key()`,
que sí los quita, así que "azucar" encuentra "AZÚCAR".
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")

#: Palabras que se dejan en minúscula al mostrar en formato título.
_MINOR_WORDS = {"de", "del", "la", "las", "el", "los", "y", "con", "para", "en", "a"}


def upper(value: str | None) -> str:
    """MAYÚSCULAS, sin espacios de sobra. El formato de guardado del catálogo."""
    if not value:
        return ""
    return _WHITESPACE.sub(" ", str(value).strip()).upper()


def clean(value: str | None) -> str:
    """Sólo limpia espacios, sin cambiar mayúsculas. Para notas y comentarios,
    donde forzar mayúsculas se leería como un grito."""
    if not value:
        return ""
    return _WHITESPACE.sub(" ", str(value).strip())


def strip_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value)
    return "".join(c for c in normalized if unicodedata.category(c) != "Mn")


def search_key(value: str | None) -> str:
    """Clave para comparar y buscar: sin acentos, sin espacios extra, en
    mayúsculas. `search_key("Azúcar")` == `search_key("AZUCAR")`."""
    if not value:
        return ""
    return strip_accents(upper(value))


def title(value: str | None) -> str:
    """Formato título en español, para mostrar donde MAYÚSCULAS se vería duro.

    "CAJA DE CHOCOLATES" → "Caja de Chocolates"
    """
    if not value:
        return ""
    words = clean(value).lower().split(" ")
    result = []
    for index, word in enumerate(words):
        if index > 0 and word in _MINOR_WORDS:
            result.append(word)
        else:
            result.append(word[:1].upper() + word[1:])
    return " ".join(result)


def normalize_barcode(value: str | None) -> str:
    """Códigos de barras: sin espacios ni guiones.

    Los lectores a veces mandan espacios sobrantes, y la gente escribe
    "7501-0001" a mano. Sin normalizar, el mismo código no se encuentra.
    """
    if not value:
        return ""
    return re.sub(r"[\s\-]", "", str(value)).upper()


def similar(a: str | None, b: str | None) -> bool:
    """¿Son el mismo texto ignorando acentos y mayúsculas?"""
    return search_key(a) == search_key(b)
