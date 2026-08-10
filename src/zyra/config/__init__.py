"""Configuración: rutas, ajustes de usuario y tema visual."""

from zyra.config.paths import (
    backup_dir,
    data_dir,
    database_url,
    log_dir,
    resource_path,
)
from zyra.config.settings import Settings, get_settings

__all__ = [
    "Settings",
    "get_settings",
    "data_dir",
    "log_dir",
    "backup_dir",
    "database_url",
    "resource_path",
]
