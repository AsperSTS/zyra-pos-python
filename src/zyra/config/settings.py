"""Ajustes persistentes del negocio (settings.json en la carpeta de datos)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

from zyra.config.paths import data_dir

SETTINGS_FILENAME = "settings.json"


@dataclass
class Settings:
    """Preferencias del usuario. Todo tiene default: nunca bloquea el arranque."""

    business_name: str = "Mi Negocio"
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

    #: Cada cuántos minutos se vuelca el WAL al archivo principal. Acota lo que
    #: se perdería en un corte de luz: con 5 min, a lo más se pierden 5 min de
    #: ventas en vez de todo lo que lleve la app abierta.
    checkpoint_minutes: int = 5
    #: Exigir caja abierta para poder cobrar. Sin esto las ventas quedarían
    #: fuera de todo corte.
    require_open_register: bool = True
    #: Conteo a ciegas: al cerrar, primero se captura lo contado y sólo
    #: después se revela lo esperado. Si el cajero ve el número antes, cuadra
    #: el conteo con la pantalla en vez de con el cajón, y el corte deja de
    #: detectar faltantes. Apagarlo sólo tiene sentido si el dueño es quien
    #: cuenta.
    blind_cash_count: bool = True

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
        known = {f for f in cls.__dataclass_fields__ if not f.startswith("_")}
        instance = cls(**{k: v for k, v in raw.items() if k in known})
        instance._path = path
        return instance

    def save(self, path: Path | None = None) -> None:
        """Escribe el archivo. `path` explícito gana sobre el recordado.

        Hace falta poder forzar la ruta porque `_path` se fija al cargar y la
        carpeta de datos puede cambiar después (modo portable, restauración de
        un respaldo, pruebas). Sin el parámetro, se guardaría en la carpeta
        vieja sin avisar.
        """
        target = path or self._path or (data_dir() / SETTINGS_FILENAME)
        payload = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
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
