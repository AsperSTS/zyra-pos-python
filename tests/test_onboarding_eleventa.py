"""Primer arranque: importar directamente desde Eleventa (sin pasar por un respaldo .zyrabak)."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
from sqlalchemy import create_engine

from zyra.data.database import session_scope
from zyra.data.migrations import sync_schema
from zyra.data.models import Product
from zyra.migration.eleventa.direct import Control, Report, _Run
from zyra.services import import_service, setup_service
from zyra.ui.dialogs.onboarding import PAGE_ACCOUNT, PAGE_BUSINESS, PAGE_IMPORT, PAGE_PIN, PAGE_WELCOME, OnboardingDialog


@pytest.fixture()
def wizard(db, qapp):
    dialog = OnboardingDialog()
    dialog.show()
    qapp.processEvents()
    yield dialog
    dialog.close()


def _base_importada(path: Path) -> Path:
    """Una base con la forma de la que produce el importador, sin necesitar el .FDB."""
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    con = sqlite3.connect(path)
    run = _Run(con, Report("PDVDATA.FDB", "0" * 64, 1, "11.2"))
    run.insert("products", {"barcode": "9001", "name": "PRODUCTO DE ELEVENTA", "search_name": "PRODUCTO DE ELEVENTA", "sale_price": 1000, "stock": 5000})
    run.insert("migration_runs", {"started_at": "2025-01-01 00:00:00", "source_name": "PDVDATA.FDB", "source_sha256": "0" * 64,
                                  "source_size": 1, "ods": "11.2", "status": "ok"})
    con.commit()
    con.close()
    return path


def _resultado(path: Path, ok: bool = True):
    reporte = Report("PDVDATA.FDB", "0" * 64, 10, "11.2")
    reporte.controls = [Control("ventas", "10", "10" if ok else "9", ok)]
    return import_service.ImportResult(path, reporte)


def _esperar(qapp, condicion, segundos=20):
    limite = time.time() + segundos
    while not condicion() and time.time() < limite:
        qapp.processEvents()
        time.sleep(0.01)
    assert condicion()


def _importar(wizard, qapp, monkeypatch, resultado):
    monkeypatch.setattr(import_service, "import_eleventa", lambda source: resultado)
    wizard.choice_eleventa.click()
    assert wizard.pages.currentIndex() == PAGE_IMPORT
    wizard.import_panel.set_source(Path("PDVDATA.FDB"))
    wizard.import_panel.start()
    _esperar(qapp, lambda: wizard.import_panel.result is not None)


def test_la_bienvenida_ofrece_tres_caminos_con_textos_profesionales(wizard):
    titulos = [c.accessibleName() for c in (wizard.choice_new, wizard.choice_eleventa, wizard.choice_backup)]
    assert titulos == ["Negocio nuevo", "Importar desde Eleventa", "Restaurar un respaldo de Zyra"]


def test_importar_de_eleventa_lleva_a_crear_la_cuenta_del_dueno_con_los_datos_ya_cargados(wizard, qapp, monkeypatch, tmp_path):
    _importar(wizard, qapp, monkeypatch, _resultado(_base_importada(tmp_path / "imp.sqlite")))
    assert wizard.import_panel.lbl_result.text().startswith("La información se copió completa")
    assert wizard.btn_import_continue.isEnabled()
    wizard.btn_import_continue.click()
    assert wizard.imported and wizard.pages.currentIndex() == PAGE_BUSINESS
    assert not wizard.btn_business_back.isVisible()  # ya no se puede volver a elegir "negocio nuevo"
    with session_scope() as db:
        assert [p.name for p in db.query(Product).all()] == ["PRODUCTO DE ELEVENTA"]
    assert setup_service.is_first_run()  # los datos están, pero falta el dueño
    wizard.inp_business.setText("Abarrotes La Esperanza")
    wizard.inp_user.setText("rosa")
    wizard.inp_user.setFocus()
    QTest.keyClick(wizard.inp_user, Qt.Key_Return)
    assert wizard.pages.currentIndex() == PAGE_ACCOUNT
    wizard.inp_email.setText("rosa@ejemplo.com")
    wizard.inp_password.setText("tienda2026")
    wizard.inp_password2.setText("tienda2026")
    QTest.keyClick(wizard.inp_password2, Qt.Key_Return)
    assert wizard.pages.currentIndex() == PAGE_PIN
    QTest.keyClicks(wizard.inp_pin, "5829")
    QTest.keyClicks(wizard.inp_pin2, "5829")
    assert wizard.result() == QDialog.DialogCode.Accepted and wizard.session.role == "owner"
    with session_scope() as db:
        assert db.query(Product).count() == 1  # crear al dueño no borra lo importado


def test_con_diferencias_en_la_conciliacion_no_se_puede_continuar(wizard, qapp, monkeypatch, tmp_path):
    _importar(wizard, qapp, monkeypatch, _resultado(_base_importada(tmp_path / "imp.sqlite"), ok=False))
    assert "no coinciden" in wizard.import_panel.lbl_result.text()
    assert not wizard.btn_import_continue.isEnabled()
    wizard.btn_import_continue.click()
    assert not wizard.imported and wizard.pages.currentIndex() == PAGE_IMPORT
    with session_scope() as db:
        assert db.query(Product).count() == 0


def test_un_archivo_que_falla_deja_el_asistente_en_su_sitio(wizard, qapp, monkeypatch):
    from zyra.ui.dialogs import import_eleventa as modulo

    mensajes = []
    monkeypatch.setattr(modulo, "error", lambda parent, titulo, texto: mensajes.append(texto))

    def falla(source):
        raise import_service.ImportError_("el archivo está dañado")

    monkeypatch.setattr(import_service, "import_eleventa", falla)
    wizard.choice_eleventa.click()
    wizard.import_panel.set_source(Path("PDVDATA.FDB"))
    wizard.import_panel.start()
    _esperar(qapp, lambda: bool(mensajes))
    assert mensajes == ["el archivo está dañado"]
    assert not wizard.btn_import_continue.isEnabled() and wizard.btn_import_back.isEnabled()


def test_si_no_se_puede_usar_la_base_se_dice_y_no_se_avanza(wizard, qapp, monkeypatch, tmp_path):
    _importar(wizard, qapp, monkeypatch, _resultado(_base_importada(tmp_path / "imp.sqlite")))

    def rechaza(path):
        raise import_service.ImportError_("no se pudo reemplazar la base")

    monkeypatch.setattr(import_service, "adopt", rechaza)
    wizard.btn_import_continue.click()
    assert wizard.lbl_import_error.isVisible() and "no se pudo reemplazar" in wizard.lbl_import_error.text()
    assert not wizard.imported and wizard.pages.currentIndex() == PAGE_IMPORT
    assert wizard.btn_import_continue.isEnabled()  # se puede reintentar


def test_atras_regresa_a_la_bienvenida(wizard):
    wizard.choice_eleventa.click()
    wizard.btn_import_back.click()
    assert wizard.pages.currentIndex() == PAGE_WELCOME


def test_no_hay_atras_a_media_importacion(wizard, qapp, monkeypatch, tmp_path):
    import threading

    soltar = threading.Event()
    monkeypatch.setattr(import_service, "import_eleventa", lambda source: (soltar.wait(10), _resultado(_base_importada(tmp_path / "x.sqlite")))[1])
    wizard.choice_eleventa.click()
    wizard.import_panel.set_source(Path("PDVDATA.FDB"))
    wizard.import_panel.start()
    qapp.processEvents()
    assert not wizard.btn_import_back.isEnabled() and wizard.import_panel.progress.isVisibleTo(wizard)
    soltar.set()
    _esperar(qapp, lambda: wizard.import_panel.result is not None)
    assert wizard.btn_import_back.isEnabled()


def test_de_punta_a_punta_con_el_archivo_real(wizard, qapp, tmp_path):
    import os

    candidatos = [os.environ.get("ZYRA_TEST_FDB"), Path(__file__).resolve().parent.parent / "migration db" / "PDVDATA.FDB"]
    fdb = next((Path(c) for c in candidatos if c and Path(c).exists()), None)
    if fdb is None:
        pytest.skip("sin PDVDATA.FDB (ZYRA_TEST_FDB)")
    wizard.choice_eleventa.click()
    wizard.import_panel.set_source(fdb)
    wizard.import_panel.start()
    _esperar(qapp, lambda: wizard.import_panel.result is not None, segundos=120)
    assert wizard.import_panel.result.ok
    wizard.btn_import_continue.click()
    with session_scope() as db:
        assert db.query(Product).count() == 635
    assert wizard.imported and setup_service.is_first_run()
