"""`zyra-backup` — respaldos desde la terminal.

Existe para dos situaciones donde la interfaz no sirve: la app no abre (base
dañada) y respaldos programados con el Programador de tareas de Windows.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from zyra.core.formatting import fmt_money  # noqa: F401  (formato consistente)


def _setup(quiet: bool = False) -> None:
    from zyra.core.logging import setup_logging

    setup_logging(level="WARNING" if quiet else "INFO", capture_exceptions=False)


def cmd_create(args) -> int:
    from zyra.services.backup_service import BackupError, create_backup

    try:
        path = create_backup(
            destination=Path(args.destino) if args.destino else None,
            note=args.nota,
        )
    except BackupError as exc:
        print(f"No se pudo crear el respaldo:\n  {exc}", file=sys.stderr)
        return 1

    print(f"Respaldo creado:\n  {path}\n  {path.stat().st_size / 1_048_576:.1f} MB")
    return 0


def cmd_list(args) -> int:
    from zyra.services.backup_service import list_backups

    backups = list_backups()
    if not backups:
        print("No hay respaldos todavía.")
        return 0

    print(f"{len(backups)} respaldo(s):\n")
    for info in backups:
        marca = "  " if info.is_valid else "! "
        print(f"{marca}{info.name}")
        print(f"    {info.stored.modified:%d/%m/%Y %H:%M} · {info.stored.size_mb:.1f} MB")
        if info.manifest:
            print(f"    {info.manifest.business_name} — {info.manifest.summary()}")
            if info.manifest.note:
                print(f"    nota: {info.manifest.note}")
        else:
            print(f"    PROBLEMA: {info.problem}")
        print()
    return 0


def cmd_verify(args) -> int:
    from zyra.services.backup_service import verify

    valido, detalle = verify(Path(args.archivo))
    print(("OK   " if valido else "FALLA") + f"  {detalle}")
    return 0 if valido else 1


def cmd_restore(args) -> int:
    from zyra.services.backup_service import BackupError, restore_backup, verify

    path = Path(args.archivo)
    valido, detalle = verify(path)
    if not valido:
        print(f"No se puede restaurar:\n  {detalle}", file=sys.stderr)
        return 1

    print(detalle)
    if not args.si:
        # Restaurar reemplaza el negocio entero; sin confirmación explícita, un
        # comando mal tecleado se lo lleva.
        respuesta = input("\n¿Reemplazar los datos actuales? [escriba SI]: ")
        if respuesta.strip().upper() != "SI":
            print("Cancelado.")
            return 1

    try:
        # Desde la terminal ya se tiene acceso a los archivos de la base.
        manifest = restore_backup(path, check_permission=False)
    except BackupError as exc:
        print(f"La restauración falló:\n  {exc}", file=sys.stderr)
        return 1

    print(f"\nRestaurado: {manifest.business_name} — {manifest.summary()}")
    return 0


def cmd_optimize(args) -> int:
    from zyra.services.backup_service import optimize_database

    result = optimize_database()
    print(
        f"Base optimizada:\n"
        f"  antes:    {result['antes_mb']:.1f} MB\n"
        f"  después:  {result['despues_mb']:.1f} MB\n"
        f"  liberado: {result['liberado_mb']:.1f} MB"
    )
    return 0


def cmd_status(args) -> int:
    from zyra.services.backup_service import database_stats

    stats = database_stats()
    print(f"Base de datos: {stats['ruta']}")
    print(f"Tamaño:        {stats['tamano_mb']:.1f} MB")
    print(f"Carpeta:       {stats['carpeta_datos']}")
    print(f"Estado:        {'sana' if stats['sana'] else 'CON PROBLEMAS: ' + stats['detalle']}")
    print("\nContenido:")
    for tabla, filas in sorted(stats["filas"].items()):
        if filas:
            print(f"  {tabla:<18} {filas:>8,}".replace(",", " "))
    return 0 if stats["sana"] else 1


def cmd_schema(args) -> int:
    """Diagnóstico del esquema. Para cuando la app no abre por una columna."""
    from zyra.data.database import get_db
    from zyra.data.migrations import schema_diff

    diferencias = schema_diff(get_db().engine)
    pendiente = (
        diferencias["tablas"] + diferencias["columnas"] + diferencias["indices"]
    )

    if not pendiente:
        print("El esquema está al día.")
    else:
        print("Falta aplicar:")
        for tabla in diferencias["tablas"]:
            print(f"  tabla   {tabla}")
        for columna in diferencias["columnas"]:
            print(f"  columna {columna}")
        for indice in diferencias["indices"]:
            print(f"  índice  {indice}")
        print("\nSe aplica solo al abrir la app.")

    if diferencias["revisar"]:
        print("\nRequiere revisión manual:")
        for aviso in diferencias["revisar"]:
            print(f"  {aviso}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zyra-backup", description="Respaldos de Zyra"
    )
    parser.add_argument("--quiet", action="store_true", help="Menos mensajes")
    sub = parser.add_subparsers(dest="comando", required=True)

    crear = sub.add_parser("crear", help="Cree un respaldo")
    crear.add_argument("--destino", help="Ruta exacta (por ejemplo, una USB)")
    crear.add_argument("--nota", default="", help="Nota para recordar por qué")
    crear.set_defaults(func=cmd_create)

    listar = sub.add_parser("listar", help="Lista los respaldos disponibles")
    listar.set_defaults(func=cmd_list)

    verificar = sub.add_parser("verificar", help="Comprueba un respaldo sin restaurarlo")
    verificar.add_argument("archivo")
    verificar.set_defaults(func=cmd_verify)

    restaurar = sub.add_parser("restaurar", help="Restaura un respaldo")
    restaurar.add_argument("archivo")
    restaurar.add_argument("--si", action="store_true", help="No preguntar")
    restaurar.set_defaults(func=cmd_restore)

    optimizar = sub.add_parser("optimizar", help="Compacta la base")
    optimizar.set_defaults(func=cmd_optimize)

    estado = sub.add_parser("estado", help="Tamaño, contenido y salud")
    estado.set_defaults(func=cmd_status)

    esquema = sub.add_parser("esquema", help="Qué le falta al esquema de la base")
    esquema.set_defaults(func=cmd_schema)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup(args.quiet)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
