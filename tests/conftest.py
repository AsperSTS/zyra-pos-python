"""Fixtures compartidas.

Cada test corre contra una base SQLite temporal: `reset_db` reemplaza el
singleton, así que nada toca la base real del usuario.
"""

from __future__ import annotations

import os

import pytest

# Sin pantalla: las pruebas que crean widgets corren igual en CI.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from zyra.config.settings import reload_settings
from zyra.data.database import reset_db
from zyra.services import auth_service


@pytest.fixture(scope="session")
def qapp():
    """Una sola QApplication para todas las pruebas que tocan Qt."""
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _clean_session():
    """Ninguna prueba hereda la sesión de la anterior."""
    auth_service.logout()
    yield
    auth_service.logout()


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("ZYRA_DATA_DIR", str(tmp_path))
    # `get_settings()` está cacheado con lru_cache y recuerda la ruta del
    # archivo. Sin limpiarlo, una prueba leería los ajustes de la anterior.
    reload_settings()
    manager = reset_db(f"sqlite:///{tmp_path / 'test.db'}")
    yield manager
    manager.dispose()


@pytest.fixture()
def as_admin(db):
    """Sesión de administrador: puede todo."""
    auth_service.ensure_default_admin()
    return auth_service.login("ADMIN", "1234")


@pytest.fixture()
def catalog(as_admin):
    """Dos productos con costo conocido, para verificar utilidades.

    **No abre la caja**: hay pruebas que verifican justo que sin turno abierto
    no se puede vender. Quien necesite vender usa la fixture `caja`.
    """
    from zyra.services import catalog_service

    catalog_service.create_product(
        {
            "barcode": "1001",
            "name": "REFRESCO",
            "sale_price": 20.0,
            "cost_price": 12.0,
            "stock": 10.0,
            "stock_min": 3.0,
        }
    )
    catalog_service.create_product(
        {
            "barcode": "1002",
            "name": "GALLETAS",
            "sale_price": 15.0,
            "cost_price": 9.0,
            "stock": 2.0,
            "stock_min": 5.0,
        }
    )
    return catalog_service


@pytest.fixture()
def caja(catalog):
    """Catálogo cargado y caja abierta. Para todo lo que implique cobrar."""
    from zyra.services import cash_service

    cash_service.open_session(0.0)
    return catalog
