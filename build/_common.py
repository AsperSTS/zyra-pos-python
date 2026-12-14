"""Lógica compartida por los scripts de compilación de Mac y Windows.

Los dos scripts corren Nuitka con casi los mismos argumentos; lo único que
cambia de verdad es el formato del ícono y el empaquetado final (.app vs .exe).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
ENTRY_POINT = SRC_DIR / "zyra" / "app.py"
DIST_DIR = PROJECT_ROOT / "dist"
BUILD_DIR = PROJECT_ROOT / "build" / "nuitka"
ASSETS_DIR = PROJECT_ROOT / "assets"

APP_NAME = "Zyra"
COMPANY = "Zyra POS"
DESCRIPTION = "Zyra — Punto de Venta"


def read_version() -> str:
    init = SRC_DIR / "zyra" / "__init__.py"
    for line in init.read_text(encoding="utf-8").splitlines():
        if line.startswith("APP_VERSION"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


def find_icon(extension: str) -> Path | None:
    """Busca `assets/icon.<ext>`. **El ícono es opcional**: si no está, se
    compila igual con el de Python y sólo se avisa."""
    candidate = ASSETS_DIR / f"icon.{extension}"
    if candidate.exists():
        return candidate
    return None


def base_arguments(version: str) -> list[str]:
    """Argumentos de Nuitka comunes a las dos plataformas."""
    return [
        sys.executable,
        "-m",
        "nuitka",
        "--assume-yes-for-downloads",
        "--standalone",
        # Sin este plugin, Nuitka no empaqueta los plugins de plataforma de Qt
        # y el binario arranca y muere con "could not load the Qt platform
        # plugin".
        "--enable-plugin=pyside6",
        # matplotlib trae datos (fuentes, estilos) que no son importables.
        "--include-package-data=matplotlib",
        # Los íconos son fuentes (.ttf) y un JSON con el mapa de nombres dentro
        # de qtawesome: sin esto los botones salen sin ícono en el binario.
        "--include-package-data=qtawesome",
        "--include-package=zyra",
        # SQLAlchemy resuelve dialectos por nombre en tiempo de ejecución, así
        # que el análisis estático no los ve.
        "--include-module=sqlalchemy.dialects.sqlite",
        f"--output-dir={BUILD_DIR}",
        f"--product-name={APP_NAME}",
        f"--file-version={version}",
        f"--product-version={version}",
        f"--file-description={DESCRIPTION}",
        # Ícono de la ventana en tiempo de ejecución (`resource_path("icon.png")`): sin esto el binario no lo trae.
        *(
            [f"--include-data-files={ASSETS_DIR / 'icon.png'}=assets/icon.png"]
            if (ASSETS_DIR / "icon.png").exists()
            else []
        ),
        # Fuera de la app: sólo alargan el build y engordan el binario.
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=IPython",
        # Ya no es dependencia (Reportes agrupa en SQL). Si está instalado en el
        # entorno, matplotlib lo importaría de forma opcional y sumaría ~100 MB.
        "--nofollow-import-to=pandas",
    ]


def environment() -> dict:
    """`zyra` vive en src/, así que el import tiene que encontrarlo."""
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{SRC_DIR}{os.pathsep}{existing}" if existing else str(SRC_DIR)
    return env


def check_nuitka() -> bool:
    try:
        subprocess.run(
            [sys.executable, "-m", "nuitka", "--version"],
            capture_output=True,
            check=True,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(
            "Nuitka no está instalado en este intérprete.\n"
            f"  {sys.executable} -m pip install nuitka",
            file=sys.stderr,
        )
        return False


def clean() -> None:
    for path in (BUILD_DIR, DIST_DIR):
        if path.exists():
            shutil.rmtree(path)
            print(f"  borrado {path}")


def run(command: list[str]) -> int:
    print("  " + " ".join(command) + "\n")
    started = time.time()
    result = subprocess.run(command, cwd=PROJECT_ROOT, env=environment())
    if result.returncode == 0:
        print(f"\nCompilado en {(time.time() - started) / 60:.1f} min")
    else:
        print("\nLa compilación falló.", file=sys.stderr)
    return result.returncode


def directory_size(path: Path) -> float:
    """Tamaño en MB."""
    if path.is_file():
        return path.stat().st_size / 1_048_576
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1_048_576


def report(artifact: Path | None) -> None:
    if artifact is None or not artifact.exists():
        print("  aviso: no se encontró el artefacto esperado.", file=sys.stderr)
        return
    print(f"  salida: {artifact}  ({directory_size(artifact):.1f} MB)")
