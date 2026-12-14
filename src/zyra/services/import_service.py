"""Importar los datos de otro sistema (hoy, Eleventa) a Zyra, desde Zyra.

Dos pasos separados a propósito:

1. **Importar** (`import_eleventa`): lee el `.FDB` (una copia; el original no se toca) y escribe una base NUEVA en la
   carpeta de importaciones, con su reporte de conciliación. No toca la base de Zyra en uso: se revisa el resultado antes.
2. **Usar esa base** (`adopt`): la pone como la base de Zyra, con respaldo previo de la actual. Se niega si la
   conciliación no cuadró, salvo que se pida expresamente.
"""

from __future__ import annotations

import datetime as _dt
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from loguru import logger

from zyra.config.paths import data_dir
from zyra.migration.eleventa.direct import MigrationError, Report, migrate
from zyra.migration.summary import render, summarize
from zyra.services import backup_service


class ImportError_(Exception):  # noqa: N818 - evita chocar con el ImportError de Python
    """No se pudo importar o usar la base importada."""


@dataclass(frozen=True)
class ImportResult:
    path: Path
    report: Report
    summary_text: str = ""  # resumen de los últimos días, para compararlo con Eleventa

    @property
    def ok(self) -> bool:
        return self.report.ok

    @property
    def headline(self) -> str:
        """Qué pasó, dicho para quien no sabe de bases de datos."""
        if self.ok:
            return "La información se copió completa y coincide con Eleventa."
        return "Algunos datos no coinciden con Eleventa. Revise los detalles antes de usar esta información."

    @property
    def summary(self) -> str:
        """Lo que se copió, con palabras de tienda: «635 productos, 2,931 ventas, 856 cortes de caja…»."""
        names = (("products", "producto", "productos"), ("sales", "venta", "ventas"), ("refunds", "devolución", "devoluciones"),
                 ("cash_sessions", "corte de caja", "cortes de caja"), ("stock_entries", "movimiento de inventario", "movimientos de inventario"))
        parts = []
        for key, one, many in names:
            count = int(self.report.rows_out.get(key, 0))
            if count:
                parts.append(f"{count:,} {one if count == 1 else many}")
        return "Se copiaron: " + ", ".join(parts) + "." if parts else "No se encontró información para copiar."


def import_dir() -> Path:
    path = data_dir() / "importaciones"
    path.mkdir(parents=True, exist_ok=True)
    return path


def import_eleventa(source: Path, output: Path | None = None) -> ImportResult:
    """Importa `source` (un PDVDATA.FDB) a una base nueva y devuelve el resultado. Nunca escribe sobre una base existente."""
    source = Path(source)
    if not source.is_file():
        raise ImportError_("No se encontró el archivo de Eleventa.")
    if output is None:
        output = import_dir() / f"eleventa-{_dt.datetime.now():%Y-%m-%d_%H%M%S}.sqlite"
    try:
        report = migrate(source, output)
    except MigrationError as exc:
        raise ImportError_(str(exc)) from exc
    except Exception as exc:  # un archivo que no es Firebird, dañado o de otra versión: se dice, no se tira la app
        logger.exception("Error importando de Eleventa")
        raise ImportError_(f"No se pudo leer el archivo: {exc}") from exc
    (output.with_suffix(".reporte.txt")).write_text(report.text(), encoding="utf-8")
    try:
        summary_text = render(summarize(output))
    except Exception:  # el resumen es una ayuda: si falla, la importación no se pierde
        logger.exception("No se pudo armar el resumen de la importación")
        summary_text = ""
    if summary_text:
        (output.with_suffix(".resumen.txt")).write_text(summary_text, encoding="utf-8")
    logger.info(f"Importación lista: {output.name} ({'cuadra' if report.ok else 'con diferencias'})")
    return ImportResult(output, report, summary_text)


def adopt(path: Path, allow_differences: bool = False) -> None:
    """Pone la base importada como la base de Zyra (con respaldo previo de la actual)."""
    path = Path(path)
    if not path.is_file():
        raise ImportError_("La base importada ya no existe.")
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
            row = con.execute("SELECT status FROM migration_runs ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.DatabaseError as exc:
        raise ImportError_("Ese archivo no es una base importada por Zyra.") from exc
    if row is None:
        raise ImportError_("Ese archivo no es una base importada por Zyra.")
    if row[0] != "ok" and not allow_differences:
        raise ImportError_("La conciliación de esa importación no cuadró; no puede utilizarse sin revisarla antes.")
    from zyra.config.settings import get_settings

    settings = get_settings()
    if settings.eleventa_imported_at:
        # Una segunda importación reemplazaría también las ventas y cambios hechos después de la primera.
        raise ImportError_("Esta computadora ya usa datos de Eleventa. No es posible importarlos de nuevo sin perder "
                           "lo que se registró después.")
    try:
        backup_service.replace_database(path, note="Automático antes de usar la base importada")
    except backup_service.BackupError as exc:
        raise ImportError_(str(exc)) from exc
    from datetime import datetime

    settings = get_settings()
    settings.eleventa_imported_at = datetime.now().isoformat(timespec="seconds")
    settings.save()
