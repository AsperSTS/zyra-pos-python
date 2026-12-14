"""El empaquetado no se prueba corriendo Windows aquí, pero sí se vigila lo que lo rompió o lo puede romper en silencio:
versiones que se desalinean, módulos que el compilador deja fuera y que la app sí usa, y los pasos del flujo de CI."""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "zyra"


def _leer(*partes: str) -> str:
    return ROOT.joinpath(*partes).read_text(encoding="utf-8")


def test_las_versiones_coinciden():
    from zyra import APP_VERSION

    pyproject = tomllib.loads(_leer("pyproject.toml"))["project"]["version"]
    iss = re.search(r'#define AppVersion\s+"([^"]+)"', _leer("installer", "zyra.iss")).group(1)
    assert pyproject == APP_VERSION == iss


def test_el_instalador_y_el_compilador_hablan_del_mismo_ejecutable():
    iss = _leer("installer", "zyra.iss")
    build = _leer("build", "build_windows.py") + _leer("build", "_common.py")
    app = re.search(r'#define AppName\s+"([^"]+)"', iss).group(1)
    exe = re.search(r'#define AppExeName\s+"([^"]+)"', iss).group(1)
    assert f'APP_NAME = "{app}"' in build
    assert f"--output-filename={{APP_NAME}}.exe" in build and exe == f"{app}.exe"
    assert f'Source: "..\\dist\\{{#AppName}}\\*"' in iss  # la carpeta que arma build_windows.collect()


def _excluidos() -> list[str]:
    """Paquetes de zyra que el compilador NO sigue (`--nofollow-import-to=zyra.…`), en cualquier script de build."""
    texto = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "build").glob("*.py"))
    return re.findall(r'--nofollow-import-to=(zyra[\w.]*)', texto)


def _importados_por_la_app(excluidos: list[str]) -> dict[str, set[str]]:
    """{módulo de zyra: archivos que lo importan}, mirando también los imports dentro de funciones."""
    usados: dict[str, set[str]] = {}
    for archivo in SRC.rglob("*.py"):
        modulo = ".".join(("zyra", *archivo.relative_to(SRC).with_suffix("").parts)).removesuffix(".__init__")
        if any(modulo == e or modulo.startswith(e + ".") for e in excluidos):
            continue  # lo que está dentro de lo excluido no cuenta como "usado por la app"
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            nombres = []
            if isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0:
                nombres = [nodo.module, *(f"{nodo.module}.{a.name}" for a in nodo.names)]
            elif isinstance(nodo, ast.Import):
                nombres = [a.name for a in nodo.names]
            for nombre in nombres:
                if nombre.startswith("zyra"):
                    usados.setdefault(nombre, set()).add(modulo)
    return usados


def test_el_compilador_no_deja_fuera_nada_que_la_app_importe():
    """Esto habría atrapado `--nofollow-import-to=zyra.migration` cuando el asistente de importación pasó a la app."""
    excluidos = _excluidos()
    problemas = [
        f"{nombre} (lo importa {', '.join(sorted(quienes))})"
        for nombre, quienes in _importados_por_la_app(excluidos).items()
        for e in excluidos
        if nombre == e or nombre.startswith(e + ".")
    ]
    assert problemas == []


def test_el_vigilante_si_detecta_un_paquete_excluido_que_se_usa(monkeypatch):
    import sys

    modulo = sys.modules[__name__]
    monkeypatch.setattr(modulo, "_excluidos", lambda: ["zyra.migration"])
    usados = _importados_por_la_app(["zyra.migration"])
    # el asistente de importación (en zyra.services) sí importa zyra.migration: con ese paquete excluido saltaría la alarma
    assert any(n.startswith("zyra.migration") for n in usados)


@pytest.mark.parametrize("archivo", ["build_windows.py", "build_macos.py"])
def test_los_scripts_de_build_incluyen_toda_la_app(archivo):
    comun = _leer("build", "_common.py")
    assert "--include-package=zyra" in comun
    assert "--include-package-data=qtawesome" in comun and "--include-package-data=matplotlib" in comun
    assert "--enable-plugin=pyside6" in comun
    assert (ROOT / "build" / archivo).is_file()


def test_el_flujo_de_ci_corre_pruebas_compila_hace_autoprueba_y_arma_el_instalador():
    flujo = _leer(".github", "workflows", "build-windows.yml")
    orden = [flujo.index(paso) for paso in ("python -m pytest", "build\\build_windows.py", "--autoprueba", "ISCC.exe")]
    assert orden == sorted(orden)  # en ese orden: un binario que no pasa la autoprueba no llega al instalador
    paso = flujo[flujo.index("name: Autoprueba del binario"):flujo.index("name: Construir el instalador")]
    assert "throw" in paso and "ExitCode" in paso  # y si falla, el flujo falla


def test_el_instalador_ofrece_la_autoprueba_y_no_borra_los_datos():
    iss = _leer("installer", "zyra.iss")
    assert "--autoprueba --autoprueba-aviso" in iss
    assert "%APPDATA%" in iss and "NO se toca" in iss


def test_el_icono_de_la_app_existe_en_los_tres_formatos():
    """Sin estos archivos la app sale con el ícono genérico de Python (en macOS, Windows y dentro de la ventana)."""
    from PySide6.QtGui import QImage

    assets = ROOT / "assets"
    assert (assets / "icon.icns").is_file() and (assets / "icon.ico").is_file() and (assets / "icon.png").is_file()
    imagen = QImage(str(assets / "icon.png"))
    assert not imagen.isNull() and imagen.width() == imagen.height() == 1024
    assert (assets / "icon.icns").read_bytes()[:4] == b"icns"
    assert (assets / "icon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00"
