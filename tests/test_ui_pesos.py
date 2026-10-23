"""Que la interfaz no vuelva a usar letra muy gruesa.

Política (ver `WEIGHT_*` en `config/theme.py`): 400 para el texto corrido y 600 para
títulos, cifras, encabezados y botones. Un 700 o 800 en la hoja de estilos o en un
estilo en línea, o una negrita completa de Qt, hace que la pantalla se vea
pesada y que nada destaque. Este archivo lo revisa leyendo el código.

Los reportes impresos (`report_pdf.py`, `printing.py`) no cuentan: la impresora
no tiene la misma jerarquía visual y ahí sí se usa negrita para los totales.
"""

from __future__ import annotations

import re
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "src" / "zyra" / "ui"
PRINT_ONLY = {"report_pdf.py", "printing.py"}

TOO_HEAVY = re.compile(r"font-weight\s*:\s*\{?\s*(700|800|900|bold)\b", re.IGNORECASE)
QT_BOLD = re.compile(r"QFont\.Bold\b|setBold\(\s*True\s*\)")


def _ui_files():
    return [path for path in UI_DIR.rglob("*.py") if path.name not in PRINT_ONLY]


def test_ningun_estilo_usa_700_ni_800():
    hallazgos = []
    for path in _ui_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if TOO_HEAVY.search(line):
                hallazgos.append(f"{path.relative_to(UI_DIR)}:{number}: {line.strip()[:90]}")
    assert not hallazgos, "Letra demasiado gruesa:\n" + "\n".join(hallazgos)


def test_no_hay_negrita_completa_de_qt_en_la_pantalla():
    hallazgos = []
    for path in _ui_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if QT_BOLD.search(line):
                hallazgos.append(f"{path.relative_to(UI_DIR)}:{number}: {line.strip()[:90]}")
    assert not hallazgos, "Use QFont.DemiBold (600) en vez de Bold:\n" + "\n".join(hallazgos)
