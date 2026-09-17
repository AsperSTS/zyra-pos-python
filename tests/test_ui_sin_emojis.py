"""Que no vuelvan a entrar emojis como íconos en la interfaz.

Un emoji lo dibuja la fuente del sistema: en la PC de una tienda con Windows 10
puede salir en blanco y negro, distinto, o como un cuadro vacío. Los íconos van
por `zyra.ui.icons`.

La prueba lee el código con `ast` y revisa **sólo los textos que llegan a la
pantalla**: los docstrings y comentarios pueden mencionar emojis para explicar
por qué no se usan.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "src" / "zyra" / "ui"

EMOJI = re.compile(
    "["
    "\U0001f300-\U0001faff"  # pictogramas, caras, objetos
    "☀-➿"  # símbolos varios y dingbats (✅ ✏ ⚠)
    "＋"  # ＋ de ancho completo
    "]"
)

#: Símbolos tipográficos que sí se permiten: no son íconos, son texto.
ALLOWED = {"▲", "▼", "●", "·", "—", "…", "→", "×"}


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def test_no_hay_emojis_en_textos_de_la_interfaz():
    hallazgos: list[str] = []
    for path in sorted(UI_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings:
                continue
            encontrados = {c for c in EMOJI.findall(node.value) if c not in ALLOWED}
            if encontrados:
                relativo = path.relative_to(UI_DIR)
                hallazgos.append(f"{relativo}:{node.lineno} {''.join(sorted(encontrados))}")

    assert not hallazgos, (
        "Emojis usados como íconos (usa zyra.ui.icons):\n  " + "\n  ".join(hallazgos)
    )
