#!/usr/bin/env python3
"""Compila Zyra para Windows con Nuitka.

**Tiene que correr EN Windows.** Nuitka compila a C y usa el compilador y las
DLLs del sistema anfitrión: no hay cross-compilación desde macOS. Si lo corres
en la Mac te dice qué opciones tienes en vez de fallar con un error críptico.

    python build\\build_windows.py              # carpeta con Zyra.exe
    python build\\build_windows.py --onefile    # un solo .exe
    python build\\build_windows.py --clean

El ícono es opcional: si existe `assets/icon.ico` se usa; si no, se compila
igual y sólo se avisa.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (  # noqa: E402
    APP_NAME,
    BUILD_DIR,
    COMPANY,
    DIST_DIR,
    ENTRY_POINT,
    base_arguments,
    check_nuitka,
    clean,
    find_icon,
    read_version,
    report,
    run,
)

CROSS_COMPILE_HELP = """\
Este script compila para Windows y debe correr en Windows.
Nuitka no hace cross-compilación desde macOS ni Linux.

Desde tu Mac, las opciones son:
  1. VM de Windows x64 (Parallels/UTM) y correr esto adentro.
  2. Una PC con Windows en la red.
  3. GitHub Actions — el workflow existe pero es manual:
       Actions → Build Windows → Run workflow

Para probar en la Mac:  python build/build_macos.py
"""


def build_command(args, version: str) -> list[str]:
    command = base_arguments(version)
    command += [
        f"--output-filename={APP_NAME}.exe",
        f"--company-name={COMPANY}",
        "--copyright=© Zyra POS",
        # OJO: aquí se excluía el paquete de migración ("sólo se usa desde la CLI"). Ya no es cierto: el
        # asistente "Importar de Eleventa" (Ajustes → Respaldos) y el resumen diario viven en `zyra.migration`, y sin
        # ese paquete el .exe fallaría con ImportError justo al importar. `tests/test_packaging.py` lo vigila.
    ]

    if args.onefile:
        command.append("--onefile")
        # Sin esto, --onefile descomprime en %TEMP% con un nombre distinto en
        # cada arranque y Windows Defender lo revisa entero cada vez.
        command.append("--onefile-tempdir-spec={CACHE_DIR}/Zyra/{VERSION}")

    if args.console:
        command.append("--windows-console-mode=force")
    else:
        command.append("--windows-console-mode=disable")

    icon = find_icon("ico")
    if icon:
        command.append(f"--windows-icon-from-ico={icon}")
    else:
        print("  ícono: assets/icon.ico no existe — se compila sin ícono propio")

    command.append(str(ENTRY_POINT))
    return command


def collect(args) -> Path | None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    if args.onefile:
        source = BUILD_DIR / f"{APP_NAME}.exe"
        if not source.exists():
            return None
        target = DIST_DIR / f"{APP_NAME}.exe"
        shutil.copy2(source, target)
        return target

    source = BUILD_DIR / "app.dist"
    if not source.exists():
        return None
    target = DIST_DIR / APP_NAME
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila Zyra para Windows")
    parser.add_argument("--onefile", action="store_true", help="Un solo .exe")
    parser.add_argument(
        "--console",
        action="store_true",
        help="Deja la ventana de consola visible (útil para ver logs)",
    )
    parser.add_argument("--clean", action="store_true", help="Borra builds previos")
    args = parser.parse_args()

    if sys.platform != "win32":
        print(CROSS_COMPILE_HELP, file=sys.stderr)
        return 1

    if not check_nuitka():
        return 1

    version = read_version()
    print(f"Compilando {APP_NAME} v{version} para Windows")
    print(f"  entrada: {ENTRY_POINT}")
    print(f"  modo:    {'onefile' if args.onefile else 'carpeta'}\n")

    if args.clean:
        clean()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    code = run(build_command(args, version))
    if code != 0:
        return code

    report(collect(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
