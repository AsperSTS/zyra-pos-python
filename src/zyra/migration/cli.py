"""CLI de migración: `zyra-migrate`.

    zyra-migrate inspect  "migration db/PDVDATA.FDB"
    zyra-migrate extract  "localhost:/ruta/PDVDATA.FDB" -o staging.db
    zyra-migrate introspect staging.db
    zyra-migrate profile  staging.db -o perfil_eleventa.json
    zyra-migrate load     staging.db -p perfil_eleventa.json --dry-run
    zyra-migrate load     staging.db -p perfil_eleventa.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

DEFAULT_STAGING = "staging_eleventa.db"
DEFAULT_PROFILE = "perfil_eleventa.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="zyra-migrate",
        description="Migra datos de Eleventa (Firebird) hacia Zyra.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser(
        "inspect", help="Diagnostica un .FDB sin necesidad de Firebird."
    )
    p_inspect.add_argument("fdb", help="Ruta al archivo .FDB")

    p_import = sub.add_parser(
        "import-fdb",
        help="Migra un .FDB de Eleventa a un SQLite NUEVO (esquema v2), sin Firebird ni software externo.",
    )
    p_import.add_argument("fdb", help="Ruta al PDVDATA.FDB (se lee una copia; el original no se toca)")
    p_import.add_argument("-o", "--output", required=True, help="Archivo SQLite nuevo (no se escribe sobre uno existente)")
    p_import.add_argument("--overwrite", action="store_true", help="Reemplazar el destino si ya existe")
    p_import.add_argument("--report", help="Guardar el reporte de conciliación en este archivo de texto")

    p_summary = sub.add_parser(
        "resumen",
        help="Resumen por día de una base de Zyra o importada (tickets, totales, efectivo, existencias) para comparar con Eleventa.",
    )
    p_summary.add_argument("database", help="Base SQLite de Zyra o la que dejó import-fdb")
    p_summary.add_argument("--dias", type=int, default=7, help="Cuántos días mostrar (por omisión 7)")
    p_summary.add_argument("--dia", help="Último día a mostrar, AAAA-MM-DD (por omisión, el último con ventas)")
    p_summary.add_argument("--productos", help="Códigos de los productos a revisar, separados por coma (por omisión, los 10 más vendidos)")
    p_summary.add_argument("--csv", help="Guardar también el resumen en este archivo CSV")

    p_extract = sub.add_parser(
        "extract", help="Vuelca la base Firebird a un archivo de staging."
    )
    p_extract.add_argument("dsn", help="DSN Firebird, p.ej. localhost:/ruta/PDVDATA.FDB")
    p_extract.add_argument("-o", "--output", default=DEFAULT_STAGING)
    p_extract.add_argument("-u", "--user", default="SYSDBA")
    p_extract.add_argument("-P", "--password", default="masterkey")
    p_extract.add_argument("-c", "--charset", default="WIN1252")

    p_introspect = sub.add_parser(
        "introspect", help="Lista tablas y columnas del staging."
    )
    p_introspect.add_argument("staging", nargs="?", default=DEFAULT_STAGING)
    p_introspect.add_argument("-t", "--table", help="Detalle de una tabla")

    p_profile = sub.add_parser(
        "profile", help="Genera el perfil de mapeo a partir del staging."
    )
    p_profile.add_argument("staging", nargs="?", default=DEFAULT_STAGING)
    p_profile.add_argument("-o", "--output", default=DEFAULT_PROFILE)

    p_load = sub.add_parser("load", help="Carga el staging en la base de Zyra.")
    p_load.add_argument("staging", nargs="?", default=DEFAULT_STAGING)
    p_load.add_argument("-p", "--profile", default=DEFAULT_PROFILE)
    p_load.add_argument(
        "--dry-run", action="store_true", help="Sólo cuenta, no escribe nada."
    )
    p_load.add_argument("--data-dir", help="Carpeta de datos de Zyra a usar.")

    return parser


# ── Comandos ─────────────────────────────────────────────────────────────


def cmd_import_fdb(args) -> int:
    from zyra.migration.eleventa.direct import MigrationError, migrate
    from zyra.migration.eleventa.fdb_reader import FdbError

    try:
        report = migrate(args.fdb, args.output, overwrite=args.overwrite)
    except (MigrationError, FdbError) as exc:
        print(f"No se migró nada: {exc}", file=sys.stderr)
        return 2
    text = report.text()
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    print(f"\nBase nueva: {args.output}")
    return 0 if report.ok else 1


def cmd_summary(args) -> int:
    from zyra.migration.summary import render, summarize, write_csv

    codes = [c.strip() for c in args.productos.split(",") if c.strip()] if args.productos else None
    try:
        summary = summarize(Path(args.database), days=max(1, args.dias), end_day=args.dia, product_codes=codes)
    except (OSError, ValueError) as exc:
        print(f"No se pudo leer la base: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # una base que no es de Zyra
        print(f"Esa base no tiene la forma de Zyra: {exc}", file=sys.stderr)
        return 2
    print(render(summary))
    if args.csv:
        write_csv(summary, Path(args.csv))
        print(f"\nGuardado en {args.csv}")
    return 0


def cmd_inspect(args) -> int:
    from zyra.migration.eleventa.source import inspect_file

    try:
        info = inspect_file(args.fdb)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(info.describe())
    print()
    print(f"  Motor requerido:  {info.recommended_engine}")
    print(f"  Firebird válidos: {info.engine_range}")
    print()
    print("  Un cliente Firebird más nuevo que el archivo falla con")
    print("  'unsupported on-disk structure'. Ver docs/MIGRACION_ELEVENTA.md.")
    return 0


def cmd_extract(args) -> int:
    from zyra.migration.eleventa.source import FirebirdSource, FirebirdUnavailable
    from zyra.migration.staging import StagingDB

    try:
        source = FirebirdSource(args.dsn, args.user, args.password, args.charset)
        source.connect()
    except FirebirdUnavailable as exc:
        print(f"\n{exc}\n", file=sys.stderr)
        return 2

    print(f"Conectado con {source.driver_name}.")
    staging = StagingDB(args.output)
    schema: dict[str, list[dict]] = {}
    total = 0

    try:
        tables = source.list_tables()
        print(f"{len(tables)} tablas de usuario encontradas.\n")
        for table in tables:
            try:
                schema[table] = source.describe_table(table)
                columns, rows = source.read_table(table)
                written = staging.write_table(table, columns, rows)
                total += written
                print(f"  {table:<32} {written:>8} filas")
            except Exception as exc:
                print(f"  {table:<32} ERROR: {exc}", file=sys.stderr)

        staging.set_meta("source_dsn", args.dsn)
        staging.set_meta("schema", schema)
    finally:
        source.close()
        staging.close()

    print(f"\nStaging escrito en {args.output} ({total:,} filas en total).")
    print(f"Siguiente paso:  zyra-migrate profile {args.output}")
    return 0


def cmd_introspect(args) -> int:
    from zyra.migration.staging import StagingDB

    if not Path(args.staging).exists():
        print(f"No existe {args.staging}. Corre 'extract' primero.", file=sys.stderr)
        return 1

    with StagingDB(args.staging) as staging:
        if args.table:
            print(f"{args.table} — {staging.row_count(args.table):,} filas")
            for column in staging.columns(args.table):
                print(f"  {column}")
            return 0

        tables = staging.table_names()
        print(f"{len(tables)} tablas en {args.staging}:\n")
        for table in tables:
            count = staging.row_count(table)
            columns = ", ".join(staging.columns(table)[:8])
            more = "…" if len(staging.columns(table)) > 8 else ""
            print(f"  {table:<30} {count:>8} filas   {columns}{more}")
    return 0


def cmd_profile(args) -> int:
    from zyra.migration.eleventa.mapping import build_profile
    from zyra.migration.staging import StagingDB

    if not Path(args.staging).exists():
        print(f"No existe {args.staging}. Corre 'extract' primero.", file=sys.stderr)
        return 1

    with StagingDB(args.staging) as staging:
        profile = build_profile(staging)

    profile.to_json(args.output)

    print(f"Perfil escrito en {args.output}\n")
    for name, entity in profile.entities.items():
        if entity.resolved:
            print(f"  ✓ {name:<14} ← {entity.source_table} ({len(entity.columns)} columnas)")
        else:
            print(f"  ✗ {name:<14} sin tabla equivalente")
    print("\nRevisa el JSON antes de cargar; corrige lo que no haya resuelto bien.")
    return 0


def cmd_load(args) -> int:
    if args.data_dir:
        import os

        from zyra.config.paths import ENV_DATA_DIR

        os.environ[ENV_DATA_DIR] = args.data_dir

    from zyra.core.logging import setup_logging
    from zyra.migration.eleventa.importer import load_from_staging
    from zyra.migration.eleventa.mapping import Profile

    setup_logging()

    if not Path(args.staging).exists():
        print(f"No existe {args.staging}.", file=sys.stderr)
        return 1
    if not Path(args.profile).exists():
        print(f"No existe {args.profile}. Corre 'profile' primero.", file=sys.stderr)
        return 1

    profile = Profile.from_json(args.profile)
    report = load_from_staging(args.staging, profile, dry_run=args.dry_run)
    print(report.render())
    if args.dry_run:
        print("\n(dry-run: no se escribió nada)")
    return 0


COMMANDS = {
    "import-fdb": cmd_import_fdb,
    "resumen": cmd_summary,
    "inspect": cmd_inspect,
    "extract": cmd_extract,
    "introspect": cmd_introspect,
    "profile": cmd_profile,
    "load": cmd_load,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
