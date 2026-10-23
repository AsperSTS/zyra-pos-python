"""Tono de los textos de la interfaz.

Guía: `docs/GUIA_DE_TEXTOS.md`. Los textos que ve el usuario son formales e impersonales: instrucciones en imperativo de
usted ("Escriba…", "Seleccione…"), sin tuteo ("tu", "te", "escribe"), sin coloquialismos ("ahorita", "a mano", "se pica") y con
etiquetas sustantivas ("Costo", "Precio de venta"), no frases ("Lo compraste en"). Esta prueba revisa todas las cadenas de la
interfaz y de los servicios, y falla con la lista de lo que haya que corregir.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "zyra"
SCOPE = ("ui/", "services/", "core/", "cli/", "config/")
SKIP_FILES = {"core/serialization.py", "ui/stylesheet.py"}  # texto para desarrolladores / CSS
SKIP_DIRS = ("ui/debug/",)

PRONOUNS = r"tu|tus|tú|te|ti|contigo|vos"
TUTEO_IMPERATIVES = (
    "escribe elige agrega revisa selecciona escanea repite espera haz pídele pídeselo dale dile márcales pásales tenlo ábrela "
    "ciérralo escríbelo revísalo anótalo guárdalo escanéalo corrige verifica confirma anota intenta"
).split()
TUTEO_VERBS = (
    "olvidas olvidaste recuperas entras quieres puedes tienes necesitas vendes compraste contaste vas ganas pierdes debes "
    "cubres eres sabes llevas guardaste hiciste estás verás dejas"
).split()
SLANG = ["ahorita", "chamba", "nomás", "tiendita", "a mano", "se pica", "pica", "oye", "órale", "ándale", "ojo"]
PATTERN = re.compile(r"\b(" + "|".join([PRONOUNS, *TUTEO_IMPERATIVES, *TUTEO_VERBS, *SLANG]) + r")\b", re.IGNORECASE)

#: (archivo, fragmento) que sí pueden llevar una de esas palabras: se explica por qué.
ALLOWED = {
}


def _strings(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant):
                skip.add(id(first.value))
        # Los mensajes de log y las excepciones de programación son para quien desarrolla, no para el cajero.
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) \
                and node.func.value.id == "logger":
            skip.update(id(child) for child in ast.walk(node))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
            text = node.value
            if len(text) >= 4 and re.search(r"\s", text) or len(text) >= 4 and text.endswith(":"):
                yield node.lineno, text


def _offenders() -> list[str]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if not rel.startswith(SCOPE) or rel in SKIP_FILES or rel.startswith(SKIP_DIRS):
            continue
        for line, text in _strings(path):
            match = PATTERN.search(text)
            if match and (rel, match.group(0).lower()) not in ALLOWED:
                found.append(f"{rel}:{line} «{match.group(0)}» en: {text.strip()[:110]!r}")
    return found


def test_la_interfaz_no_tutea_ni_usa_coloquialismos():
    assert _offenders() == []


@pytest.mark.parametrize("etiqueta", [
    "Lo compraste en", "Lo vendes en", "Cuántas unidades", "Tienes ahorita", "Avisar cuando queden", "¿Cuánto contaste",
])
def test_las_etiquetas_de_formulario_ya_no_son_frases(etiqueta):
    """Las etiquetas del formulario son sustantivos: «Costo», «Precio de venta», «Cantidad», «Existencia»."""
    for path in SRC.rglob("*.py"):
        assert etiqueta not in path.read_text(encoding="utf-8"), f"{path.relative_to(SRC)}: {etiqueta}"


def test_el_detector_si_detecta():
    for malo in ("Escribe tu nombre", "Revisa que tenga @", "Te quedan 3 intentos", "ahorita no hay", "Lo vendes en"):
        assert PATTERN.search(malo), malo
    for bueno in ("Escriba su nombre", "Revise que tenga @", "Quedan 3 intentos", "Precio de venta", "El producto se vende"):
        assert not PATTERN.search(bueno), bueno
