"""Respaldo y restauración.

El caso de uso real: el dueño compra una computadora nueva, o la vieja se
descompone, y tiene que mover **todo** su negocio a otra PC. Un archivo, una
copia a la USB, un doble clic del otro lado.

## Formato `.zyrabak`

Un ZIP con tres cosas:

```
manifiesto.json    qué contiene, de qué versión, checksum del .db
zyra.db            la base, copiada con la API de respaldo de SQLite
settings.json      configuración del negocio (nombre, ticket, etc.)
```

Decisiones y por qué:

- **ZIP, no el .db pelón.** Sin manifiesto no hay forma de saber si el archivo
  es de Zyra, de qué versión, ni si llegó completo. Un .db suelto restaurado
  desde una versión futura corrompería la instalación en silencio.
- **Checksum SHA-256 del .db.** Las USB fallan y las copias se truncan. Es la
  diferencia entre "este respaldo no sirve" y descubrirlo tres meses después.
- **Se guarda el esquema, no sólo los datos.** Al restaurar se compara con el
  esquema actual y se avisa si el respaldo es de una versión más nueva.
- **Nunca se sobrescribe sin red de seguridad**: antes de restaurar se hace un
  respaldo automático de lo que había. Restaurar el archivo equivocado es un
  error de un clic; perder el negocio por eso, inaceptable.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import shutil
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

from loguru import logger

from zyra import APP_VERSION
from zyra.config.paths import data_dir, settings_path
from zyra.data.database import get_db, reset_db
from zyra.data.storage import BACKUP_SUFFIX, LocalStorage, StorageBackend, StoredBackup

#: Versión del *formato* del respaldo, no de la app. Sólo sube si cambia la
#: estructura del ZIP, para que una versión vieja sepa que no puede leerlo.
BACKUP_FORMAT_VERSION = 1

MANIFEST_NAME = "manifiesto.json"
DATABASE_NAME = "zyra.db"
SETTINGS_NAME = "settings.json"

#: Cuántos respaldos automáticos se conservan antes de borrar el más viejo.
AUTO_BACKUP_KEEP = 10


class BackupError(Exception):
    """El respaldo no se pudo crear o el archivo no se puede restaurar."""


@dataclass
class Manifest:
    """Lo que va dentro de `manifiesto.json`."""

    format_version: int
    app_version: str
    created_at: str
    business_name: str
    database_sha256: str
    database_bytes: int
    #: Filas por tabla. Permite enseñar "1 240 productos, 8 902 ventas" antes
    #: de restaurar, para que el usuario confirme que es el archivo correcto.
    table_counts: dict[str, int] = field(default_factory=dict)
    #: Tablas presentes en el esquema al momento de respaldar.
    tables: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def created(self) -> _dt.datetime:
        return _dt.datetime.fromisoformat(self.created_at)

    @property
    def total_rows(self) -> int:
        return sum(self.table_counts.values())

    def summary(self) -> str:
        """Resumen legible, para el diálogo de restaurar."""
        counts = self.table_counts
        parts = []
        for table, label in (
            ("products", "productos"),
            ("sales", "ventas"),
            ("loans", "fiados"),
            ("customers", "clientes"),
        ):
            if counts.get(table):
                parts.append(f"{counts[table]:,} {label}".replace(",", " "))
        return " · ".join(parts) or "sin datos"


@dataclass(frozen=True)
class BackupInfo:
    """Un respaldo listado, con su manifiesto ya leído."""

    stored: StoredBackup
    manifest: Manifest | None
    #: None si el manifiesto se pudo leer; si no, por qué no.
    problem: str | None = None

    @property
    def name(self) -> str:
        return self.stored.name

    @property
    def is_valid(self) -> bool:
        return self.manifest is not None


# ── Crear ────────────────────────────────────────────────────────────────


def create_backup(
    destination: Path | None = None,
    note: str = "",
    backend: StorageBackend | None = None,
    automatic: bool = False,
) -> Path:
    """Crea un respaldo y devuelve dónde quedó.

    `destination` fuerza una ruta exacta (para "Guardar como..." a una USB).
    Si se omite, va al almacenamiento configurado con un nombre con fecha.
    """
    db = get_db()
    if db.file_path() is None:
        raise BackupError("Sólo se pueden respaldar bases SQLite en archivo.")

    healthy, detail = db.integrity_check()
    if not healthy:
        # Respaldar una base dañada propaga el daño y da falsa tranquilidad.
        raise BackupError(
            f"La base de datos tiene un problema y no se puede respaldar: {detail}\n"
            "Restaura el último respaldo bueno antes de seguir."
        )

    with tempfile.TemporaryDirectory(prefix="zyra-backup-") as workspace:
        staging = Path(workspace)
        db_copy = db.backup_to(staging / DATABASE_NAME)

        manifest = Manifest(
            format_version=BACKUP_FORMAT_VERSION,
            app_version=APP_VERSION,
            created_at=_dt.datetime.now().isoformat(timespec="seconds"),
            business_name=_business_name(),
            database_sha256=_sha256(db_copy),
            database_bytes=db_copy.stat().st_size,
            table_counts=db.table_counts(),
            tables=sorted(db.table_counts()),
            note=note,
        )

        archive = staging / "backup.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(
                MANIFEST_NAME,
                json.dumps(asdict(manifest), indent=2, ensure_ascii=False),
            )
            bundle.write(db_copy, DATABASE_NAME)

            # `get_settings()` escribe el archivo si aún no existía. Sin esto,
            # un respaldo hecho antes de que el usuario tocara la
            # configuración viajaría sin el nombre del negocio ni el pie del
            # ticket, y en la PC nueva aparecería como "Mi Negocio".
            _ensure_settings_file()
            settings = settings_path()
            if settings.exists():
                bundle.write(settings, SETTINGS_NAME)

        if destination is not None:
            destination = Path(destination)
            if destination.suffix != BACKUP_SUFFIX:
                destination = destination.with_suffix(BACKUP_SUFFIX)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(archive, destination)
            final = destination
        else:
            backend = backend or LocalStorage()
            if not backend.available():
                raise BackupError(
                    f"No se puede escribir en {backend.label}. "
                    "Verifique que el disco tenga espacio y permisos."
                )
            final = Path(backend.put(archive, _backup_name(automatic)))

    size_mb = final.stat().st_size / 1_048_576
    if not automatic:
        from zyra.data.models.audit import AUDIT_BACKUP
        from zyra.services import audit_service

        audit_service.record(AUDIT_BACKUP, f"{final.name} ({size_mb:.1f} MB)")
    logger.info(f"Respaldo creado: {final.name} ({size_mb:.1f} MB)")
    return final


def _backup_name(automatic: bool) -> str:
    stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    prefix = "auto" if automatic else "zyra"
    return f"{prefix}_{stamp}{BACKUP_SUFFIX}"


# ── Inspeccionar ─────────────────────────────────────────────────────────


def read_manifest(path: Path) -> Manifest:
    """Lee el manifiesto sin restaurar nada.

    Es lo que permite enseñar "de qué es este archivo" **antes** de que el
    usuario acepte sobrescribir su negocio.
    """
    path = Path(path)
    if not path.exists():
        raise BackupError(f"No existe el archivo {path.name}.")

    try:
        with zipfile.ZipFile(path) as bundle:
            if MANIFEST_NAME not in bundle.namelist():
                raise BackupError(
                    f"{path.name} no parece un respaldo de Zyra "
                    "(le falta el manifiesto)."
                )
            raw = json.loads(bundle.read(MANIFEST_NAME))
    except zipfile.BadZipFile as exc:
        raise BackupError(
            f"{path.name} está dañado o incompleto. Si se copió desde una USB, "
            "cópielo de nuevo."
        ) from exc

    known = {f.name for f in Manifest.__dataclass_fields__.values()}
    return Manifest(**{k: v for k, v in raw.items() if k in known})


def list_backups(backend: StorageBackend | None = None) -> list[BackupInfo]:
    """Respaldos disponibles, con su manifiesto leído si se puede."""
    backend = backend or LocalStorage()
    results = []
    for stored in backend.list():
        try:
            manifest = read_manifest(Path(stored.handle))
            results.append(BackupInfo(stored, manifest))
        except BackupError as exc:
            results.append(BackupInfo(stored, None, str(exc)))
    return results


def verify(path: Path) -> tuple[bool, str]:
    """¿Este archivo sirve para restaurar? (sirve, explicación)

    Comprueba las tres cosas que fallan en la práctica: que sea un ZIP válido,
    que traiga la base, y que la base llegó completa (checksum).
    """
    try:
        manifest = read_manifest(path)
    except BackupError as exc:
        return False, str(exc)

    if manifest.format_version > BACKUP_FORMAT_VERSION:
        return False, (
            f"El respaldo es de un formato más nuevo (v{manifest.format_version}) "
            f"que esta versión de Zyra (v{BACKUP_FORMAT_VERSION}). "
            "Actualiza Zyra para poder restaurarlo."
        )

    damaged = (
        "El respaldo llegó incompleto o dañado. "
        "Cópielo de nuevo desde el origen; si venía en una USB, pruebe con otra."
    )

    try:
        with zipfile.ZipFile(path) as bundle:
            if DATABASE_NAME not in bundle.namelist():
                return False, "El respaldo no contiene la base de datos."
            with tempfile.TemporaryDirectory(prefix="zyra-verify-") as workspace:
                extracted = Path(bundle.extract(DATABASE_NAME, workspace))
                digest = _sha256(extracted)
    except (zipfile.BadZipFile, OSError, EOFError) as exc:
        # El ZIP trae su propio CRC por archivo y salta antes que el checksum
        # del manifiesto. Sin este except, el usuario vería un traceback de
        # Python en vez de saber que su respaldo no sirve.
        logger.warning(f"Respaldo ilegible ({path.name}): {exc}")
        return False, damaged

    if digest != manifest.database_sha256:
        return False, damaged

    resumen = manifest.summary()
    contenido = "Todavía no tiene productos ni ventas." if resumen == "sin datos" else f"Contiene {resumen}."
    return True, (
        f"Respaldo de {manifest.business_name}, "
        f"del {manifest.created:%d/%m/%Y a las %H:%M}. {contenido}"
    )


# ── Restaurar ────────────────────────────────────────────────────────────


def restore_backup(path: Path, restore_settings: bool = True, check_permission: bool = True) -> Manifest:
    """Reemplaza la base actual con la del respaldo.

    Sólo el **dueño** puede restaurar sobre un negocio que ya tiene usuarios:
    reemplaza todo. Antes el permiso se revisaba sólo en la pantalla. En una
    base sin usuarios (computadora nueva, asistente de primer arranque) no hay
    nada que proteger y se permite sin sesión. `check_permission=False` es
    para la herramienta de terminal, que ya exige acceso a los archivos.

    Antes de tocar nada hace un respaldo de seguridad de lo que había. Si algo
    falla a mitad, deja la base original intacta.
    """
    path = Path(path)
    valid, detail = verify(path)
    if not valid:
        raise BackupError(detail)
    if check_permission:
        _require_restore_permission()

    manifest = read_manifest(path)
    db = get_db()
    current = db.file_path()
    if current is None:
        raise BackupError("Sólo se puede restaurar sobre una base SQLite en archivo.")

    # Red de seguridad: si el usuario se equivocó de archivo, lo de antes
    # sigue estando.
    safety: Path | None = None
    if current.exists():
        try:
            safety = create_backup(note="Automático antes de restaurar", automatic=True)
            logger.info(f"Respaldo de seguridad previo: {safety.name}")
        except BackupError as exc:
            logger.warning(f"No se pudo crear el respaldo previo: {exc}")

    with tempfile.TemporaryDirectory(prefix="zyra-restore-") as workspace:
        staging = Path(workspace)
        with zipfile.ZipFile(path) as bundle:
            bundle.extract(DATABASE_NAME, staging)
            has_settings = SETTINGS_NAME in bundle.namelist()
            if has_settings and restore_settings:
                bundle.extract(SETTINGS_NAME, staging)

        incoming = staging / DATABASE_NAME
        _assert_readable(incoming)

        # Cerrar el engine antes de mover archivos: en Windows no se puede
        # reemplazar un archivo que tiene un handle abierto.
        db.checkpoint()
        db.dispose()

        # Los sidecar del WAL pertenecen a la base vieja; si se quedan, SQLite
        # intenta aplicarlos sobre la nueva y la corrompe.
        for sidecar in (
            current.with_name(current.name + "-wal"),
            current.with_name(current.name + "-shm"),
        ):
            sidecar.unlink(missing_ok=True)

        shutil.copy2(incoming, current)

        if has_settings and restore_settings:
            shutil.copy2(staging / SETTINGS_NAME, settings_path())
            from zyra.config.settings import reload_settings

            reload_settings()

    reset_db()
    healthy, problem = get_db().integrity_check()
    if not healthy:
        raise BackupError(
            f"La base restaurada tiene un problema: {problem}. "
            + (f"La base anterior quedó en {safety.name}." if safety else "")
        )

    from zyra.data.models.audit import AUDIT_RESTORE
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_RESTORE,
        f"{path.name} — {manifest.business_name}, {manifest.summary()}",
    )
    logger.info(
        f"Respaldo restaurado: {path.name} "
        f"({manifest.business_name}, {manifest.summary()})"
    )
    return manifest


def _require_restore_permission() -> None:
    from zyra.services import auth_service, setup_service

    if not setup_service.is_first_run():
        auth_service.require("restaurar_respaldo")


def _assert_readable(db_file: Path) -> None:
    """Abre la base extraída y comprueba que SQLite la reconoce."""
    import sqlite3

    try:
        connection = sqlite3.connect(str(db_file))
        try:
            result = connection.execute("PRAGMA integrity_check").fetchone()
        finally:
            connection.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"La base del respaldo no se puede abrir: {exc}") from exc

    if not result or result[0] != "ok":
        raise BackupError(
            f"La base del respaldo está dañada: {result[0] if result else 'sin respuesta'}"
        )


# ── Respaldo automático ──────────────────────────────────────────────────


def auto_backup(keep: int = AUTO_BACKUP_KEEP) -> Path | None:
    """Respaldo automático con retención. None si hoy ya se hizo uno.

    Se llama al cerrar la app. Uno al día es el equilibrio razonable: en una
    tiendita, perder medio día de ventas duele pero se reconstruye de memoria;
    perder un mes, no.
    """
    backend = LocalStorage()
    if not backend.available():
        logger.warning("No hay dónde guardar el respaldo automático.")
        return None

    today = _dt.datetime.now().date()
    for stored in backend.list():
        if stored.name.startswith("auto_") and stored.modified.date() == today:
            logger.debug("Respaldo automático de hoy ya existe.")
            return None

    try:
        path = create_backup(note="Automático", automatic=True, backend=backend)
    except BackupError as exc:
        logger.warning(f"Respaldo automático fallido: {exc}")
        return None

    prune_backups(keep, backend)
    return path


def prune_backups(keep: int = AUTO_BACKUP_KEEP, backend: StorageBackend | None = None) -> int:
    """Borra los automáticos más viejos. Devuelve cuántos borró.

    **Sólo toca los `auto_`**: un respaldo que el usuario hizo a mano es una
    decisión suya y la app no lo borra nunca.
    """
    backend = backend or LocalStorage()
    automatic = [b for b in backend.list() if b.name.startswith("auto_")]
    removed = 0
    for stored in automatic[keep:]:
        backend.delete(stored.handle)
        logger.debug(f"Respaldo antiguo eliminado: {stored.name}")
        removed += 1
    return removed


# ── Mantenimiento ────────────────────────────────────────────────────────


def optimize_database() -> dict[str, float]:
    """Compacta y actualiza estadísticas. Devuelve MB antes y después.

    Tras meses de uso, y sobre todo tras importar desde Eleventa, el archivo
    guarda espacio libre que no devuelve solo.
    """
    db = get_db()
    path = db.file_path()
    if path is None:
        return {"antes_mb": 0.0, "despues_mb": 0.0, "liberado_mb": 0.0}

    before = path.stat().st_size / 1_048_576
    db.checkpoint()
    db.vacuum()
    db.analyze()
    after = path.stat().st_size / 1_048_576

    logger.info(f"Base optimizada: {before:.1f} MB → {after:.1f} MB")
    return {
        "antes_mb": before,
        "despues_mb": after,
        "liberado_mb": max(0.0, before - after),
    }


def database_stats() -> dict:
    """Tamaño, filas por tabla y salud. Para la pantalla de mantenimiento."""
    db = get_db()
    path = db.file_path()
    healthy, detail = db.integrity_check()
    return {
        "ruta": str(path) if path else "—",
        "tamano_mb": path.stat().st_size / 1_048_576 if path and path.exists() else 0.0,
        "carpeta_datos": str(data_dir()),
        "filas": db.table_counts(),
        "sana": healthy,
        "detalle": detail,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    # Por bloques: una base de 200 MB no cabe cómodamente en memoria.
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _business_name() -> str:
    try:
        from zyra.config.settings import get_settings

        return get_settings().business_name
    except Exception:
        return "Zyra"


def _ensure_settings_file() -> None:
    """Fuerza que `settings.json` exista, en la carpeta de datos actual."""
    try:
        from zyra.config.settings import get_settings

        target = settings_path()
        if not target.exists():
            # Ruta explícita: `get_settings()` está cacheado y su `_path`
            # puede apuntar a la carpeta de datos anterior.
            get_settings().save(target)
    except Exception:
        logger.warning("No se pudo preparar settings.json para el respaldo.")


def _carry_over_users(incoming: Path, current: Path, workspace: Path) -> Path:
    """Copia de `incoming` con los usuarios (y sus PIN) de la base `current`; así quien reemplaza no se queda sin entrar.

    Solo si `incoming` no trae usuarios propios (una base importada de otro sistema no los tiene). Los ajustes del negocio
    viven en `settings.json`, aparte de la base, y no se tocan. Se trabaja en una copia: si algo falla, no se toca nada.
    """
    import sqlite3

    merged = workspace / incoming.name
    shutil.copy2(incoming, merged)
    con = sqlite3.connect(str(merged))
    try:
        has_users = con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        if has_users is None or con.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            return merged  # la base nueva ya trae sus usuarios (o no es una base de Zyra): se respeta tal cual
        con.execute("ATTACH DATABASE ? AS anterior", (str(current),))
        try:
            old_columns = {r[1] for r in con.execute("PRAGMA anterior.table_info(users)")}
            new_columns = [r[1] for r in con.execute("PRAGMA main.table_info(users)")]
            shared = [c for c in new_columns if c in old_columns]
            if shared:
                listed = ", ".join(f'"{c}"' for c in shared)
                con.execute(f"INSERT INTO main.users ({listed}) SELECT {listed} FROM anterior.users")
            con.commit()
        finally:
            con.execute("DETACH DATABASE anterior")
    finally:
        con.close()
    return merged


def replace_database(
    incoming: Path, note: str = "Automático antes de reemplazar la base", keep_users: bool = True
) -> None:
    """Reemplaza la base actual por el archivo SQLite `incoming` (que debe estar sano), con respaldo de seguridad previo.

    Lo usa el asistente de importación para "usar esta base". Mismas garantías que `restore_backup`: sólo el dueño (o nadie
    aún, en un primer arranque), respaldo de lo que había antes, y si el archivo nuevo no abre, la base actual no se toca.
    """
    incoming = Path(incoming)
    _require_restore_permission()
    if not incoming.is_file():
        raise BackupError("El archivo a usar no existe.")
    _assert_readable(incoming)

    db = get_db()
    current = db.file_path()
    if current is None:
        raise BackupError("Sólo se puede reemplazar una base SQLite en archivo.")

    with tempfile.TemporaryDirectory(prefix="zyra-replace-") as workspace:
        if keep_users and current.exists():
            db.checkpoint()
            incoming = _carry_over_users(incoming, current, Path(workspace))
            _assert_readable(incoming)
        _swap_in(incoming, db, current, note)


def _swap_in(incoming: Path, db, current: Path, note: str) -> None:
    """Respaldo previo, cambio del archivo y comprobación de que la base nueva abre sana."""
    safety: Path | None = None
    if current.exists():
        try:
            safety = create_backup(note=note, automatic=True)
            logger.info(f"Respaldo de seguridad previo: {safety.name}")
        except BackupError as exc:
            logger.warning(f"No se pudo crear el respaldo previo: {exc}")

    url = db.engine.url.render_as_string(hide_password=False)  # se reabre EL MISMO archivo, sea cual sea
    db.checkpoint()
    db.dispose()
    for sidecar in (current.with_name(current.name + "-wal"), current.with_name(current.name + "-shm")):
        sidecar.unlink(missing_ok=True)
    shutil.copy2(incoming, current)

    reset_db(url)
    healthy, problem = get_db().integrity_check()
    if not healthy:
        raise BackupError(
            f"La base nueva tiene un problema: {problem}. " + (f"La base anterior quedó en {safety.name}." if safety else "")
        )
    logger.info(f"Base reemplazada por {incoming.name}")
