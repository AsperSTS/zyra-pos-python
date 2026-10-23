"""Que ninguna señal le pase su argumento a un parámetro opcional por error.

`clicked` manda `checked: bool`. Conectado directo a `def _quick_create(self,
initial_name="")`, el `False` llega como nombre del producto y la app truena
al picar el botón. Pasó con *Producto común* en el POS: el cajero no podía dar
de alta nada con el ratón.

La prueba lee el código: cualquier `x.clicked.connect(self.metodo)` donde
`metodo` tenga parámetros con valor por defecto es sospechoso. Para esos casos
se conecta con `lambda`.
"""

from __future__ import annotations

import ast
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "src" / "zyra" / "ui"

#: Señales que mandan un valor que el método no espera como dato.
SENALES_CON_VALOR = {"clicked", "toggled", "triggered"}


def test_clicked_no_se_conecta_a_metodos_con_parametros_opcionales():
    hallazgos: list[str] = []
    for path in sorted(UI_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        metodos = {}
        for clase in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            for funcion in clase.body:
                if isinstance(funcion, ast.FunctionDef):
                    metodos[funcion.name] = funcion
        for nodo in ast.walk(tree):
            if not (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute)):
                continue
            if nodo.func.attr != "connect" or not nodo.args:
                continue
            senal = nodo.func.value
            if not (isinstance(senal, ast.Attribute) and senal.attr in SENALES_CON_VALOR):
                continue
            destino = nodo.args[0]
            if not (isinstance(destino, ast.Attribute) and isinstance(destino.value, ast.Name)):
                continue
            if destino.value.id != "self" or destino.attr not in metodos:
                continue
            funcion = metodos[destino.attr]
            parametros = funcion.args.args[1:]
            if parametros and funcion.args.defaults:
                relativo = path.relative_to(UI_DIR)
                hallazgos.append(f"{relativo}:{nodo.lineno} {senal.attr} → self.{destino.attr}")

    assert not hallazgos, "Conecta con lambda:\n  " + "\n  ".join(hallazgos)
