#!/usr/bin/env python3
"""Compila Zyra para macOS (Apple Silicon) con Nuitka.

Para probar el binario en la misma Mac donde desarrollas. El entregable para
clientes es el de Windows — ver `build_windows.py`.

    python build/build_macos.py              # Zyra.app
    python build/build_macos.py --clean
    python build/build_macos.py --no-bundle  # carpeta suelta, build más rápido

El ícono es opcional: si existe `assets/icon.icns` se usa; si no, se compila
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


def build_command(args, version: str) -> list[str]:
    command = base_arguments(version)

    if args.bundle:
        # El .app es lo que macOS espera: doble clic, ícono en el Dock y
        # permisos por app. Sin bundle sale una carpeta con un ejecutable.
        command += [
            "--macos-create-app-bundle",
            f"--macos-app-name={APP_NAME}",
            f"--macos-app-version={version}",
            # Sin firma real: sólo para desarrollo local.
            "--macos-signed-app-name=com.zyra.pos",
        ]

    # macOS usa .icns, no .ico. Si sólo hay .ico, no sirve aquí.
    icon = find_icon("icns")
    if icon:
        command.append(f"--macos-app-icon={icon}")
    else:
        fallback = find_icon("ico")
        note = (
            "  ícono: assets/icon.icns no existe"
            + (" (hay icon.ico, pero macOS necesita .icns)" if fallback else "")
            + " — se compila sin ícono propio"
        )
        print(note)

    command.append(str(ENTRY_POINT))
    return command


def collect(args) -> Path | None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    if args.bundle:
        source = BUILD_DIR / "app.app"
        if not source.exists():
            return None
        target = DIST_DIR / f"{APP_NAME}.app"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target)
        return target

    source = BUILD_DIR / "app.dist"
    if not source.exists():
        return None
    target = DIST_DIR / f"{APP_NAME}-macos"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila Zyra para macOS")
    parser.add_argument(
        "--no-bundle",
        dest="bundle",
        action="store_false",
        help="Carpeta suelta en vez de .app (build más rápido)",
    )
    parser.add_argument("--clean", action="store_true", help="Borra builds previos")
    args = parser.parse_args()

    if sys.platform != "darwin":
        print(
            "Este script compila para macOS y debe correr en una Mac.\n"
            "  Para Windows:  python build/build_windows.py",
            file=sys.stderr,
        )
        return 1

    if not check_nuitka():
        return 1

    version = read_version()
    print(f"Compilando {APP_NAME} v{version} para macOS")
    print(f"  entrada: {ENTRY_POINT}")
    print(f"  formato: {'Zyra.app' if args.bundle else 'carpeta'}\n")

    if args.clean:
        clean()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)

    code = run(build_command(args, version))
    if code != 0:
        return code

    artifact = collect(args)
    report(artifact)
    if artifact and args.bundle:
        print(f"\n  Para abrirlo:  open '{artifact}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
