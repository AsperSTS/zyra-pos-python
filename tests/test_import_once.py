"""Importar de Eleventa: el botón desaparece tras importar y no se puede volver a usar sobre datos que ya cargó."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from zyra.config.settings import get_settings
from zyra.data.database import session_scope
from zyra.data.migrations import sync_schema
from zyra.data.models import Product
from zyra.migration.eleventa.direct import Report, _Run
from zyra.services import auth_service, import_service
from zyra.services.import_service import ImportError_


def _importada(path: Path) -> Path:
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    con = sqlite3.connect(path)
    run = _Run(con, Report("PDVDATA.FDB", "0" * 64, 1, "11.2"))
    run.insert("products", {"barcode": "9001", "name": "DE ELEVENTA", "search_name": "DE ELEVENTA", "sale_price": 1000, "stock": 1000})
    run.insert("migration_runs", {"started_at": "2025-01-01 00:00:00", "source_name": "x", "source_sha256": "0" * 64,
                                  "source_size": 1, "ods": "11.2", "status": "ok"})
    con.commit()
    con.close()
    return path


def _entrar_como_dueno():
    from zyra.data.models import User
    from zyra.data.models.users import ROLE_OWNER

    with session_scope(write=True) as db:
        dueno = User(name="DUENA", role=ROLE_OWNER)
        dueno.set_pin("5829")
        db.add(dueno)
    auth_service.logout()
    auth_service.login("DUENA", "5829")


def test_la_primera_importacion_se_usa_y_queda_registrada(caja, tmp_path):
    _entrar_como_dueno()
    import_service.adopt(_importada(tmp_path / "ok.db"))
    assert get_settings().eleventa_imported_at  # la fecha queda en los ajustes
    with session_scope() as db:
        assert [p.name for p in db.query(Product).all()] == ["DE ELEVENTA"]


def test_una_segunda_importacion_no_reemplaza_nada(caja, tmp_path):
    """Lo que se vendió después de la primera importación no se pierde."""
    _entrar_como_dueno()
    import_service.adopt(_importada(tmp_path / "primera.db"))
    with session_scope() as db:
        assert db.query(Product).count() == 1
    with pytest.raises(ImportError_, match="ya usa datos de Eleventa"):
        import_service.adopt(_importada(tmp_path / "segunda.db"))
    with session_scope() as db:
        assert [p.name for p in db.query(Product).all()] == ["DE ELEVENTA"]


def test_si_el_archivo_falla_no_queda_marcada_la_importacion(caja, tmp_path):
    _entrar_como_dueno()
    malo = tmp_path / "malo.db"
    malo.write_bytes(b"no es una base")
    with pytest.raises(ImportError_):
        import_service.adopt(malo)
    assert get_settings().eleventa_imported_at == ""


def test_la_opcion_de_importar_desaparece_en_ajustes_despues_de_usarla(caja, tmp_path, qapp, monkeypatch):
    from zyra.ui.views.settings import SettingsView

    _entrar_como_dueno()
    vista = SettingsView()
    vista.refresh()
    assert vista.btn_import_eleventa.isVisibleTo(vista) or not vista.isVisible()
    assert not vista.btn_import_eleventa.isHidden()
    import_service.adopt(_importada(tmp_path / "ok.db"))
    vista.refresh()
    assert vista.btn_import_eleventa.isHidden()
    vista.close()


def test_el_boton_de_importar_del_asistente_desaparece_tras_copiar(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs.import_eleventa import ImportEleventaPanel
    from zyra.migration.eleventa.direct import Control

    reporte = Report("PDVDATA.FDB", "0" * 64, 10, "11.2")
    reporte.controls = [Control("ventas", "10", "10", True)]
    resultado = import_service.ImportResult(tmp_path / "x.sqlite", reporte)
    monkeypatch.setattr(import_service, "import_eleventa", lambda source: resultado)
    panel = ImportEleventaPanel()
    panel.show()
    panel.set_source(tmp_path / "PDVDATA.FDB")
    assert not panel.btn_import.isHidden()
    panel.start()
    limite = time.time() + 20
    while panel.result is None and time.time() < limite:
        qapp.processEvents()
        time.sleep(0.01)
    assert panel.result is not None
    assert panel.btn_import.isHidden()  # ya no se puede pulsar otra vez
    panel.set_source(tmp_path / "otro.FDB")  # al elegir otro archivo vuelve a aparecer
    assert not panel.btn_import.isHidden()
    panel.close()


def test_si_falla_el_boton_sigue_disponible_para_reintentar(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import import_eleventa as modulo
    from zyra.ui.dialogs.import_eleventa import ImportEleventaPanel

    monkeypatch.setattr(modulo, "error", lambda *a, **k: None)
    monkeypatch.setattr(import_service, "import_eleventa", lambda source: (_ for _ in ()).throw(ImportError_("dañado")))
    panel = ImportEleventaPanel()
    panel.show()
    panel.set_source(tmp_path / "PDVDATA.FDB")
    panel.start()
    limite = time.time() + 20
    while panel.btn_import.isEnabled() is False and time.time() < limite:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert not panel.btn_import.isHidden() and panel.btn_import.isEnabled()
    panel.close()
