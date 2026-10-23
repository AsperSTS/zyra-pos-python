"""`zyra --autoprueba`: la comprobación que se corre en el binario compilado y en la PC de la tienda."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from zyra.selftest import _Report

ROOT = Path(__file__).resolve().parent.parent


def _lanzar(tmp_path, *extra, **entorno):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), QT_QPA_PLATFORM="offscreen", ZYRA_DATA_DIR=str(tmp_path / "negocio"), **entorno)
    salida = tmp_path / "reporte.txt"
    proceso = subprocess.run(
        [sys.executable, "-c", "import sys; from zyra.app import main; sys.exit(main(sys.argv[1:]))",
         "--autoprueba", "--autoprueba-salida", str(salida), *extra],
        env=env, capture_output=True, text=True, timeout=300,
    )
    return proceso, salida


def test_la_autoprueba_pasa_completa_y_guarda_su_reporte(tmp_path):
    proceso, salida = _lanzar(tmp_path)
    assert proceso.returncode == 0, proceso.stdout[-2000:] + proceso.stderr[-1000:]
    texto = salida.read_text(encoding="utf-8")
    assert "AUTOPRUEBA OK: 11 de 11 pasos." in texto
    assert "[FALLA" not in texto
    for paso in ("esquema v2", "Reporte en PDF", "Respaldo y restauración", "Importar y usar la base", "Ventanas e íconos"):
        assert paso in texto
    assert "AUTOPRUEBA OK" in proceso.stdout  # y también la imprime


def test_la_autoprueba_nunca_toca_los_datos_del_negocio(tmp_path):
    negocio = tmp_path / "negocio"
    negocio.mkdir()
    (negocio / "marca.txt").write_text("intacto")
    proceso, _salida = _lanzar(tmp_path)
    assert proceso.returncode == 0
    assert sorted(p.name for p in negocio.iterdir()) == ["marca.txt"]  # ni una base ni ajustes nuevos ahí
    assert "Datos temporales:" in proceso.stdout and str(negocio) not in proceso.stdout.split("Datos temporales:")[1].splitlines()[0]


def test_una_falla_se_anota_y_la_prueba_sigue():
    reporte = _Report()
    reporte.run("bien", lambda: "todo ok")
    reporte.run("mal", lambda: (_ for _ in ()).throw(RuntimeError("se rompió")))
    reporte.run("sigue", lambda: None)
    texto = reporte.text(["cabecera"])
    assert (reporte.failures, reporte.total) == (1, 3)
    assert "[FALLA ] mal: RuntimeError: se rompió" in texto and "[OK    ] sigue" in texto
    assert texto.endswith("AUTOPRUEBA CON 1 FALLA(S): 2 de 3 pasos.")


def test_sin_fallas_el_veredicto_es_ok():
    reporte = _Report()
    reporte.run("bien", lambda: None)
    assert reporte.text([]).endswith("AUTOPRUEBA OK: 1 de 1 pasos.")


def test_la_opcion_existe_tambien_en_el_binario():
    from zyra.app import build_parser

    ayuda = build_parser().format_help()
    assert "--autoprueba" in ayuda and "--autoprueba-salida" in ayuda


def test_una_consola_ascii_no_la_tumba_y_el_reporte_igual_se_guarda(tmp_path):
    """Lo encontró el binario compilado: con salida ASCII el guion largo del título tiraba la autoprueba al final."""
    proceso, salida = _lanzar(tmp_path, PYTHONIOENCODING="ascii", PYTHONUTF8="0")
    assert proceso.returncode == 0, proceso.stderr[-1500:]
    assert "AUTOPRUEBA OK" in salida.read_text(encoding="utf-8")
    assert "UnicodeEncodeError" not in proceso.stderr


def test_sin_consola_no_truena(tmp_path, monkeypatch, capsys):
    """El .exe de Windows se compila sin consola: `sys.stdout` es None."""
    from zyra import selftest

    monkeypatch.setattr(selftest.sys, "stdout", None)
    selftest._say("texto con acentos — y guion largo")  # no debe lanzar nada
