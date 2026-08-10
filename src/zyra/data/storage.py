"""Dónde viven los respaldos.

Hoy sólo hay una implementación —la carpeta local— pero el resto del código
habla contra el protocolo `StorageBackend`, nunca contra rutas directas. Eso es
lo que permitirá agregar respaldo en la nube (Drive, S3, WebDAV) sin tocar
`backup_service`: bastará con otra clase que cumpla el protocolo.

**Todavía no hay backend de nube y no está previsto para esta versión.** El
protocolo existe para no tener que reescribir el servicio cuando llegue.
"""

from __future__ import annotations

import datetime as _dt
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class StoredBackup:
    """Un respaldo tal como lo ve el almacenamiento, sin abrirlo."""

    name: str
    size_bytes: int
    modified: _dt.datetime
    #: Identificador propio del backend. En local es la ruta; en la nube sería
    #: el id del objeto remoto.
    handle: str

    @property
    def size_mb(self) -> float:
        return self.size_bytes / 1_048_576


@runtime_checkable
class StorageBackend(Protocol):
    """Contrato mínimo para guardar y recuperar respaldos.

    Deliberadamente pequeño: sólo lo que `backup_service` necesita. Cualquier
    backend de nube futuro implementa estos cinco métodos y nada más.
    """

    #: Nombre para mostrar en la UI ("Esta computadora", "Google Drive"...).
    label: str

    def put(self, source: Path, name: str) -> str:
        """Guarda `source` bajo `name`. Devuelve el handle."""
        ...

    def get(self, handle: str, destination: Path) -> Path:
        """Trae el respaldo `handle` a `destination`."""
        ...

    def list(self) -> list[StoredBackup]:
        """Respaldos disponibles, del más reciente al más viejo."""
        ...

    def delete(self, handle: str) -> None: ...

    def available(self) -> bool:
        """False si el destino no se puede usar ahora (disco lleno, sin red)."""
        ...


class LocalStorage:
    """Respaldos en una carpeta del disco.

    El destino por defecto es `<carpeta de datos>/backups`, pero acepta
    cualquier ruta: es lo que permite respaldar directo a una USB, que es como
    realmente se pasa una base de una PC a otra en una tiendita.
    """

    label = "Esta computadora"

    def __init__(self, root: Path | None = None):
        if root is None:
            from zyra.config.paths import backup_dir

            root = backup_dir()
        self.root = Path(root)

    def put(self, source: Path, name: str) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / name
        shutil.copy2(source, target)
        return str(target)

    def get(self, handle: str, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(handle, destination)
        return destination

    def list(self) -> list[StoredBackup]:
        if not self.root.exists():
            return []
        backups = []
        for path in self.root.glob(f"*{BACKUP_SUFFIX}"):
            info = path.stat()
            backups.append(
                StoredBackup(
                    name=path.name,
                    size_bytes=info.st_size,
                    modified=_dt.datetime.fromtimestamp(info.st_mtime),
                    handle=str(path),
                )
            )
        return sorted(backups, key=lambda b: b.modified, reverse=True)

    def delete(self, handle: str) -> None:
        Path(handle).unlink(missing_ok=True)

    def available(self) -> bool:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            # Comprobación real de escritura: una carpeta puede existir y aun
            # así no ser escribible (USB protegida, permisos de Windows).
            probe = self.root / ".zyra_write_test"
            probe.write_bytes(b"")
            probe.unlink()
            return True
        except OSError:
            return False

    def free_space_mb(self) -> float:
        try:
            return shutil.disk_usage(self.root).free / 1_048_576
        except OSError:
            return 0.0


#: Extensión de los respaldos. Propia a propósito: que el usuario no confunda
#: un respaldo de Zyra con un .zip cualquiera ni lo abra "para ver qué tiene".
BACKUP_SUFFIX = ".zyrabak"
