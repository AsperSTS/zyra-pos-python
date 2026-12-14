"""Ajustes persistentes del negocio (settings.json en la carpeta de datos)."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from zyra.config.paths import data_dir

SETTINGS_FILENAME = "settings.json"

# Una sola fuente para las listas de la UI y la validación al leer/guardar.
PRESET_OPTIONS = {
    "session_timeout_minutes": (("Nunca (recomendado)", 0), ("15 minutos", 15),
                                ("30 minutos", 30), ("1 hora", 60), ("2 horas", 120)),
    "checkpoint_minutes": (("1 minuto", 1), ("5 minutos (recomendado)", 5),
                           ("10 minutos", 10), ("15 minutos", 15)),
    "low_stock_default": (("Sin alerta por defecto", 0), ("1 unidad", 1),
                          ("3 unidades", 3), ("5 unidades (recomendado)", 5),
                          ("10 unidades", 10), ("20 unidades", 20), ("50 unidades", 50)),
    "auto_backup_keep": (("5 respaldos", 5), ("10 respaldos (recomendado)", 10),
                         ("20 respaldos", 20), ("30 respaldos", 30)),
    "dashboard_refresh_seconds": (("15 segundos", 15), ("30 segundos", 30),
                                  ("1 minuto (recomendado)", 60), ("2 minutos", 120),
                                  ("5 minutos", 300)),
}


@dataclass
class Settings:
    """Preferencias del usuario. Todo tiene default: nunca bloquea el arranque."""

    business_name: str = "Mi Negocio"
    #: Nombre del archivo del logo dentro de la carpeta de datos ("" = sin logo).
    logo_file: str = ""
    #: Cuándo se usaron datos de Eleventa en esta instalación ("" = nunca). Mientras esté, no se puede volver a importar
    #: encima: reemplazaría todo lo que se registró después.
    eleventa_imported_at: str = ""
    currency_symbol: str = "$"
    tax_rate: float = 0.0
    receipt_footer: str = "¡Gracias por su compra!"
    dashboard_refresh_seconds: int = 60
    low_stock_default: int = 5
    seed_demo_data: bool = False
    printer_name: str = ""

    #: Respaldo automático al cerrar la app, y cuántos conservar.
    auto_backup: bool = True
    auto_backup_keep: int = 10
    #: Minutos de inactividad antes de pedir el PIN de nuevo. **0 = nunca**,
    #: que es el default: en una caja, re-teclear el PIN cada rato es tedioso y
    #: no protege gran cosa. El control real es el corte de caja.
    session_timeout_minutes: int = 0

    #: Intervalo de mantenimiento del WAL; no es un intervalo de guardado.
    #: Cada operación ya se confirma con synchronous=FULL.
    checkpoint_minutes: int = 5
    #: Exigir caja abierta para poder cobrar. Apagado por defecto: en una tienda donde nadie cuenta el cajón, obligar
    #: a abrir la caja solo estorba. Quien quiera corte lo prende (y el corte se puede cerrar con o sin conteo).
    require_open_register: bool = False
    #: Conteo a ciegas: al cerrar, primero se captura lo contado y sólo
    #: después se revela lo esperado. Si el cajero ve el número antes, cuadra
    #: el conteo con la pantalla en vez de con el cajón, y el corte deja de
    #: detectar faltantes. Apagarlo sólo tiene sentido si el dueño es quien
    #: cuenta.
    blind_cash_count: bool = True

    #: Tamaño de la ventana la última vez que se cerró. En una caja la
    #: pantalla no cambia, así que abrir siempre igual ahorra un acomodo
    #: diario; y en un monitor chico, maximizada es lo único que se ve bien.
    window_width: int = 0
    window_height: int = 0
    window_maximized: bool = True

    _path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def load(cls, path: Path | None = None) -> Settings:
        path = path or (data_dir() / SETTINGS_FILENAME)
        if not path.exists():
            instance = cls()
            instance._path = path
            instance.save()
            return instance
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        defaults = cls()
        values = {}
        for key, value in raw.items():
            if key.startswith("_") or key not in cls.__dataclass_fields__:
                continue
            default = getattr(defaults, key)
            if type(value) is not type(default):
                continue
            if key in PRESET_OPTIONS and value not in {v for _, v in PRESET_OPTIONS[key]}:
                continue
            if key in ("window_width", "window_height") and not 0 <= value <= 16384:
                continue
            values[key] = value
        instance = cls(**values)
        instance._path = path
        return instance

    def save(self, path: Path | None = None) -> None:
        """Escribe el archivo. `path` explícito gana sobre el recordado.

        Hace falta poder forzar la ruta porque `_path` se fija al cargar y la
        carpeta de datos puede cambiar después (modo portable, restauración de
        un respaldo, pruebas). Sin el parámetro, se guardaría en la carpeta
        vieja sin avisar.
        """
        for key, options in PRESET_OPTIONS.items():
            value = getattr(self, key)
            if type(value) is not int or value not in {v for _, v in options}:
                raise ValueError(f"Opción de configuración no válida: {key}")
        target = path or self._path or (data_dir() / SETTINGS_FILENAME)
        payload = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        target.parent.mkdir(parents=True, exist_ok=True)
        # Reemplazo atómico: un fallo no deja settings.json escrito a medias.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent,
                                             prefix=".settings-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(json.dumps(payload, indent=2, ensure_ascii=False))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self._path = target


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.load()


def reload_settings() -> Settings:
    """Relee `settings.json` desde disco.

    Necesario tras restaurar un respaldo: el archivo cambió por debajo y la
    caché de `get_settings()` seguiría sirviendo el nombre del negocio viejo.
    """
    get_settings.cache_clear()
    return get_settings()
