"""Rutas de datos por sistema operativo.

El monolito guardaba `santos_pos.db` en el directorio de trabajo. Eso funciona
mientras se ejecuta con `python main.py`, pero rompe en una instalación real de
Windows: `C:\\Program Files\\Zyra` es de solo lectura para el usuario. Aquí se
resuelve la carpeta correcta por plataforma y se permite override por entorno
para pruebas y para instalaciones "portables" (USB).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIRNAME = "Zyra"

#: Variable de entorno para forzar la carpeta de datos (modo portable / tests).
ENV_DATA_DIR = "ZYRA_DATA_DIR"


def is_frozen() -> bool:
    """True cuando corre dentro del binario compilado (Nuitka/PyInstaller)."""
    return bool(getattr(sys, "frozen", False)) or "__compiled__" in globals()


def _platform_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"
        return Path(base) / APP_DIRNAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIRNAME
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / APP_DIRNAME.lower()


def data_dir() -> Path:
    """Carpeta raíz de datos del usuario. Se crea si no existe."""
    override = os.environ.get(ENV_DATA_DIR)
    path = Path(override).expanduser() if override else _platform_data_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_dir() -> Path:
    path = data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "zyra.db"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def database_url() -> str:
    """URL SQLAlchemy. `ZYRA_DATABASE_URL` la sobreescribe por completo."""
    override = os.environ.get("ZYRA_DATABASE_URL")
    if override:
        return override
    return f"sqlite:///{database_path()}"


def project_root() -> Path:
    """Raíz del repositorio. Sólo tiene sentido corriendo desde código."""
    # config/paths.py → config/ → zyra/ → src/ → raíz
    return Path(__file__).resolve().parents[3]


def resource_path(*parts: str) -> Path:
    """Ruta a un recurso opcional (íconos, fuentes, plantillas).

    En desarrollo viven en `assets/` en la raíz del proyecto; compilado, viajan
    junto al ejecutable. **Quien llama debe comprobar `.exists()`**: todos los
    recursos son opcionales y la app arranca sin ellos.
    """
    root = Path(sys.executable).parent / "assets" if is_frozen() else project_root() / "assets"
    return root.joinpath(*parts)


def demo_mode() -> str:
    """Marca de la ejecución actual; nunca se guarda en el respaldo del negocio."""
    return os.environ.get("ZYRA_DEMO_MODE", "")
