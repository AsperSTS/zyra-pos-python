"""Logo del negocio (opcional): se copia a la carpeta de datos, reducido, para que no dependa del archivo original."""

from __future__ import annotations

from pathlib import Path

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QImageReader

from zyra.config.paths import data_dir
from zyra.config.settings import get_settings

LOGO_NAME = "logo.png"
MAX_BYTES = 10 * 1024 * 1024
MAX_SIDE = 512  # píxeles del lado mayor: de sobra para la barra lateral y los reportes
MIN_SIDE = 16
FORMATS = ("png", "jpg", "jpeg", "bmp", "gif", "webp")


class BrandingError(Exception):
    """El archivo no sirve como logo."""


def logo_path() -> Path | None:
    """El logo guardado, o None si no hay (o se borró el archivo)."""
    name = get_settings().logo_file
    if not name:
        return None
    path = data_dir() / name
    return path if path.is_file() else None


def load_logo() -> QImage | None:
    path = logo_path()
    if path is None:
        return None
    image = QImage(str(path))
    return None if image.isNull() else image


def set_logo(source: str | Path) -> Path:
    """Valida la imagen, la reduce y la guarda como el logo del negocio."""
    source = Path(source)
    if not source.is_file():
        raise BrandingError("No se encontró el archivo.")
    if source.suffix.lower().lstrip(".") not in FORMATS:
        raise BrandingError("Elija una imagen en formato PNG, JPG, BMP, GIF o WEBP.")
    if source.stat().st_size > MAX_BYTES:
        raise BrandingError("La imagen pesa demasiado (máximo 10 MB). Elija una más ligera.")
    reader = QImageReader(str(source))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise BrandingError("No se pudo leer la imagen. Pruebe con otro archivo.")
    if min(image.width(), image.height()) < MIN_SIDE:
        raise BrandingError("La imagen es demasiado pequeña para usarse como logo.")
    if max(image.width(), image.height()) > MAX_SIDE:
        image = image.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    target = data_dir() / LOGO_NAME
    if not image.save(str(target), "PNG"):
        raise BrandingError("No se pudo guardar el logo. Revise el espacio y los permisos de la carpeta de datos.")
    settings = get_settings()
    settings.logo_file = LOGO_NAME
    settings.save()
    logger.info("Logo del negocio actualizado")
    return target


def remove_logo() -> None:
    path = logo_path()
    settings = get_settings()
    settings.logo_file = ""
    settings.save()
    if path is not None:
        path.unlink(missing_ok=True)
    logger.info("Logo del negocio quitado")
