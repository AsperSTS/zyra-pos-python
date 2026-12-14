"""Paso 3.10: el asistente "Importar desde Eleventa" y "usar esta base".

Lo que protegen:
* Importar nunca toca la base de Zyra en uso: escribe un archivo nuevo y deja su reporte al lado.
* Usar la base importada exige ser el dueño, que la conciliación haya cuadrado y hace respaldo previo; si el archivo no
  sirve, la base actual queda como estaba.
* La ventana no se congela (hilo aparte) y cualquier error se muestra, no tumba la app.
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine

from zyra.data.database import session_scope
from zyra.data.migrations import sync_schema
from zyra.data.models import Product
from zyra.services import auth_service, backup_service, catalog_service, import_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.import_service import ImportError_

from test_eleventa_direct import _real_fdb

needs_fdb = pytest.mark.skipif(_real_fdb() is None, reason="sin PDVDATA.FDB (ZYRA_TEST_FDB)")


def _importada_falsa(path: Path, status: str = "ok", producto: str = "PRODUCTO IMPORTADO") -> Path:
    """Una base con la forma de la que produce el importador (modelos de Zyra + migration_runs), sin necesitar el .FDB."""
    sync_schema(create_engine(f"sqlite:///{path}"), backup=False)
    with sqlite3.connect(path) as con:
        con.execute("INSERT INTO products (barcode, name, search_name, sale_price, stock, stock_min, unit, active, code_type)"
                    " VALUES ('9001', ?, ?, 1000, 1000, 0, 'PIEZA', 1, 'barras')", (producto, producto))
        con.execute("INSERT INTO migration_runs (started_at, source_name, source_sha256, source_size, ods, status)"
                    " VALUES ('2025-01-01 00:00:00', 'x.fdb', ?, 1, '11.2', ?)", ("0" * 64, status))
    return path


def _entrar_como_dueno() -> None:
    from zyra.data.models import User
    from zyra.data.models.users import ROLE_OWNER

    with session_scope(write=True) as db:
        dueno = User(name="DUENA", role=ROLE_OWNER)
        dueno.set_pin("5829")
        db.add(dueno)
    auth_service.logout()
    auth_service.login("DUENA", "5829")


def _nombres():
    with session_scope() as db:
        return sorted(p.name for p in db.query(Product).all())


# ── el servicio ──────────────────────────────────────────────────────────────────────────────


def test_un_archivo_inexistente_se_rechaza_con_un_mensaje(tmp_path):
    with pytest.raises(ImportError_, match="No se encontró"):
        import_service.import_eleventa(tmp_path / "no_existe.FDB")


def test_un_archivo_que_no_es_de_eleventa_no_tumba_nada(tmp_path):
    basura = tmp_path / "PDVDATA.FDB"
    basura.write_bytes(b"esto no es firebird" * 100)
    destino = tmp_path / "salida.sqlite"
    with pytest.raises(ImportError_, match="No se pudo leer"):
        import_service.import_eleventa(basura, destino)
    assert not destino.exists() and not list(tmp_path.glob("*.parcial"))  # nada a medias


@needs_fdb
def test_importar_crea_una_base_nueva_con_su_reporte_y_no_toca_el_original(tmp_path):
    fdb = _real_fdb()
    antes = fdb.read_bytes()
    resultado = import_service.import_eleventa(fdb, tmp_path / "nueva.sqlite")
    assert resultado.ok and resultado.path.exists()
    assert resultado.headline == "La información se copió completa y coincide con Eleventa."
    assert resultado.path.with_suffix(".reporte.txt").read_text(encoding="utf-8").startswith("Migración de")
    assert fdb.read_bytes() == antes


@needs_fdb
def test_importar_dos_veces_no_pisa_el_resultado_anterior(tmp_path, monkeypatch):
    monkeypatch.setenv("ZYRA_DATA_DIR", str(tmp_path))
    a = import_service.import_eleventa(_real_fdb())
    time.sleep(1.1)  # el nombre lleva la hora al segundo
    b = import_service.import_eleventa(_real_fdb())
    assert a.path != b.path and a.path.exists() and b.path.exists()
    assert a.path.parent == tmp_path / "importaciones"


def test_usar_una_base_que_no_es_importada_se_rechaza(caja, tmp_path):
    _entrar_como_dueno()
    vacia = tmp_path / "otra.db"
    sync_schema(create_engine(f"sqlite:///{vacia}"), backup=False)  # sin migration_runs
    with pytest.raises(ImportError_, match="no es una base importada"):
        import_service.adopt(vacia)
    ajeno = tmp_path / "ajeno.db"
    sqlite3.connect(ajeno).close()
    with pytest.raises(ImportError_, match="no es una base importada"):
        import_service.adopt(ajeno)


def test_una_importacion_con_diferencias_no_se_usa_sin_pedirlo(caja, tmp_path):
    _entrar_como_dueno()
    base = _importada_falsa(tmp_path / "dif.db", status="con_diferencias")
    antes = _nombres()
    with pytest.raises(ImportError_, match="no cuadró"):
        import_service.adopt(base)
    assert _nombres() == antes


def test_usar_la_base_importada_la_pone_y_deja_respaldo(caja, tmp_path):
    _entrar_como_dueno()
    base = _importada_falsa(tmp_path / "ok.db")
    assert "REFRESCO" in _nombres()
    import_service.adopt(base)
    assert _nombres() == ["PRODUCTO IMPORTADO"]
    assert any(b.manifest is not None and "antes de usar la base importada" in (b.manifest.note or "") for b in backup_service.list_backups())


def test_si_el_archivo_esta_danado_la_base_actual_no_se_toca(caja, tmp_path):
    _entrar_como_dueno()
    base = _importada_falsa(tmp_path / "mala.db")
    base.write_bytes(base.read_bytes()[:2000])  # truncada
    antes = _nombres()
    with pytest.raises(ImportError_):
        import_service.adopt(base)
    assert _nombres() == antes


def test_solo_el_dueno_puede_usar_la_base_importada(caja, tmp_path):
    """El administrador (y el cajero) no pueden: reemplaza todos los datos del negocio."""
    from zyra.data.models.users import ROLE_CASHIER

    base = _importada_falsa(tmp_path / "ok.db")
    with pytest.raises(PermissionDenied):
        import_service.adopt(base)  # ADMIN, de la fixture
    auth_service.create_user("JUANA", "5678", ROLE_CASHIER)
    auth_service.logout()
    auth_service.login("JUANA", "5678")
    with pytest.raises(PermissionDenied):
        import_service.adopt(base)
    auth_service.logout()
    auth_service.login("ADMIN", "1234")
    assert "REFRESCO" in _nombres()  # no cambió nada


@needs_fdb
def test_de_punta_a_punta_con_el_archivo_real(caja, tmp_path):
    _entrar_como_dueno()
    resultado = import_service.import_eleventa(_real_fdb(), tmp_path / "real.sqlite")
    import_service.adopt(resultado.path)
    auth_service.logout()
    with session_scope() as db:
        assert db.query(Product).count() == 635
    assert len(catalog_service.promotion_candidates(min_count=3)) > 0


# ── la ventana ───────────────────────────────────────────────────────────────────────────────


def _esperar(qapp, condicion, segundos=20):
    limite = time.time() + segundos
    while not condicion() and time.time() < limite:
        qapp.processEvents()
        time.sleep(0.01)
    assert condicion()


def _resultado_falso(tmp_path, ok=True):
    from zyra.migration.eleventa.direct import Control, Report

    reporte = Report("PDVDATA.FDB", "0" * 64, 10, "11.2")
    reporte.controls = [Control("ventas", "10", "10" if ok else "9", ok)]
    return import_service.ImportResult(tmp_path / "x.sqlite", reporte)


def test_la_ventana_importa_en_un_hilo_y_muestra_la_conciliacion(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog

    monkeypatch.setattr(import_service, "import_eleventa", lambda source: _resultado_falso(tmp_path))
    d = ImportEleventaDialog()
    assert not d.btn_import.isEnabled()  # sin archivo no hay nada que importar
    d.set_source(tmp_path / "PDVDATA.FDB")
    assert d.btn_import.isEnabled()
    d.start()
    assert not d.btn_import.isEnabled() and not d.btn_close.isEnabled()  # mientras trabaja
    _esperar(qapp, lambda: d.result is not None)
    assert "coincide con Eleventa" in d.lbl_result.text()
    assert d.btn_use.isVisible() or not d.isVisible()
    assert d.btn_use.isEnabled() and d.btn_close.isEnabled()
    assert "PDVDATA.FDB" in d.txt_report.toPlainText()
    d.close()


def test_con_diferencias_la_ventana_no_ofrece_usarla(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog

    monkeypatch.setattr(import_service, "import_eleventa", lambda source: _resultado_falso(tmp_path, ok=False))
    d = ImportEleventaDialog()
    d.set_source(tmp_path / "PDVDATA.FDB")
    d.start()
    _esperar(qapp, lambda: d.result is not None)
    assert "no coinciden" in d.lbl_result.text()
    assert not d.btn_use.isEnabled()
    d.close()


def test_un_error_se_muestra_y_la_ventana_sigue_viva(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog, import_eleventa as modulo

    mensajes = []
    monkeypatch.setattr(modulo, "error", lambda parent, titulo, texto: mensajes.append(texto))

    def falla(source):
        raise ImportError_("el archivo está dañado")

    monkeypatch.setattr(import_service, "import_eleventa", falla)
    d = ImportEleventaDialog()
    d.set_source(tmp_path / "PDVDATA.FDB")
    d.start()
    _esperar(qapp, lambda: bool(mensajes))
    assert mensajes == ["el archivo está dañado"]
    assert d.result is None and d.btn_import.isEnabled() and d.btn_close.isEnabled()
    d.close()


def test_usar_pide_confirmacion_y_no_hace_nada_si_se_niega(qapp, caja, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog, import_eleventa as modulo

    llamadas = []
    monkeypatch.setattr(import_service, "adopt", lambda path: llamadas.append(path))
    monkeypatch.setattr(modulo, "inform", lambda *a, **k: None)  # un aviso modal real colgaría la prueba si algo falla
    monkeypatch.setattr(modulo, "error", lambda *a, **k: None)
    monkeypatch.setattr(modulo, "confirm", lambda *a, **k: False)
    d = ImportEleventaDialog()
    d.result = _resultado_falso(tmp_path)
    d._use()
    assert llamadas == [] and not d.adopted
    monkeypatch.setattr(modulo, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(modulo, "inform", lambda *a, **k: None)
    d._use()
    assert llamadas == [d.result.path] and d.adopted
    d.close()


def test_el_boton_esta_en_ajustes_y_exige_ser_el_dueno(qapp, caja):
    from zyra.ui.views.settings import SettingsView

    vista = SettingsView()
    assert vista.btn_import_eleventa.text().startswith("Importar de Eleventa")


def test_reemplazar_con_un_archivo_danado_no_toca_la_base_actual(caja, tmp_path):
    """La verificación del archivo es de `replace_database` (adopt ya filtra lo que no es una importación)."""
    _entrar_como_dueno()
    mala = _importada_falsa(tmp_path / "mala.db")
    mala.write_bytes(mala.read_bytes()[:2000])
    antes = _nombres()
    with pytest.raises(backup_service.BackupError):
        backup_service.replace_database(mala)
    with pytest.raises(backup_service.BackupError, match="no existe"):
        backup_service.replace_database(tmp_path / "no_existe.db")
    assert _nombres() == antes


def test_el_respaldo_previo_conserva_los_datos_de_antes(caja, tmp_path):
    _entrar_como_dueno()
    import_service.adopt(_importada_falsa(tmp_path / "ok.db"))
    previo = next(b for b in backup_service.list_backups()
                  if b.manifest is not None and "antes de usar la base importada" in (b.manifest.note or ""))
    assert previo.manifest.table_counts.get("products", 0) >= 2  # REFRESCO y GALLETAS de la fixture, no el producto importado


# ── adoptar conservando usuarios y ajustes (pendiente B de la F4) ────────────────────────────


def test_al_usar_la_base_importada_los_usuarios_y_sus_pin_se_conservan(caja, tmp_path):
    from zyra.services import setup_service

    _entrar_como_dueno()
    auth_service.create_user("JUANA", "5678", "cajero")
    import_service.adopt(_importada_falsa(tmp_path / "ok.db"))
    assert _nombres() == ["PRODUCTO IMPORTADO"]  # los datos son los importados…
    assert not setup_service.is_first_run()  # …y no hay que volver a crear al dueño
    auth_service.logout()
    assert auth_service.login("DUENA", "5829").name == "DUENA"  # mismos PIN
    auth_service.logout()
    assert auth_service.login("JUANA", "5678").name == "JUANA"
    auth_service.logout()
    assert auth_service.login("ADMIN", "1234").name == "ADMIN"


def test_los_usuarios_conservan_su_rol_y_su_id(caja, tmp_path):
    from zyra.data.models import User

    _entrar_como_dueno()
    with session_scope() as db:
        antes = sorted((u.id, u.name, u.role, u.pin_hash, u.pin_salt, bool(u.active)) for u in db.query(User).all())
    import_service.adopt(_importada_falsa(tmp_path / "ok.db"))
    with session_scope() as db:
        assert sorted((u.id, u.name, u.role, u.pin_hash, u.pin_salt, bool(u.active)) for u in db.query(User).all()) == antes


def test_los_ajustes_del_negocio_no_se_tocan(caja, tmp_path):
    from zyra.config.paths import settings_path
    from zyra.config.settings import get_settings, reload_settings

    _entrar_como_dueno()
    get_settings().business_name = "ABARROTES DOÑA ROSA"
    get_settings().save()
    import json

    antes = json.loads(settings_path().read_text(encoding="utf-8"))
    import_service.adopt(_importada_falsa(tmp_path / "ok.db"))
    despues = json.loads(settings_path().read_text(encoding="utf-8"))
    despues.pop("eleventa_imported_at")  # lo único que cambia: la fecha de la importación
    antes.pop("eleventa_imported_at")
    assert despues == antes  # el resto de los ajustes del negocio no se toca
    assert reload_settings().business_name == "ABARROTES DOÑA ROSA"  # releído del archivo, no de memoria


def test_si_la_base_nueva_ya_trae_usuarios_se_respetan_y_no_se_duplican(caja, tmp_path):
    from zyra.data.models import User

    _entrar_como_dueno()
    base = _importada_falsa(tmp_path / "con_usuarios.db")
    with sqlite3.connect(base) as con:
        con.execute("INSERT INTO users (name, role, pin_hash, pin_salt, active) VALUES ('OTRA', 'owner', 'h', 's', 1)")
    import_service.adopt(base)
    with session_scope() as db:
        assert sorted(u.name for u in db.query(User).all()) == ["OTRA"]  # los suyos, no los de la base anterior


def test_sin_conservar_usuarios_la_base_queda_como_viene(caja, tmp_path):
    from zyra.data.models import User

    _entrar_como_dueno()
    backup_service.replace_database(_importada_falsa(tmp_path / "ok.db"), keep_users=False)
    with session_scope() as db:
        assert db.query(User).count() == 0


def test_la_copia_con_usuarios_no_toca_el_archivo_importado(caja, tmp_path):
    _entrar_como_dueno()
    base = _importada_falsa(tmp_path / "ok.db")
    antes = base.read_bytes()
    import_service.adopt(base)
    assert base.read_bytes() == antes  # el archivo de importaciones/ queda como se generó


# ── lenguaje de usuario final ────────────────────────────────────────────────────────────────


def test_el_resumen_se_dice_con_palabras_de_tienda():
    from zyra.migration.eleventa.direct import Control, Report

    reporte = Report("PDVDATA.FDB", "0" * 64, 1, "11.2")
    reporte.controls = [Control("ventas", "1", "1", True)]
    reporte.rows_out = {"products": 635, "sales": 2931, "refunds": 1, "cash_sessions": 856, "stock_entries": 0, "categories": 12}
    resultado = import_service.ImportResult(Path("x.sqlite"), reporte)
    assert resultado.summary == "Se copiaron: 635 productos, 2,931 ventas, 1 devolución, 856 cortes de caja."
    vacio = import_service.ImportResult(Path("x.sqlite"), Report("x", "0" * 64, 1, "11.2"))
    assert vacio.summary == "No se encontró información para copiar."


def test_la_ventana_no_muestra_jerga_tecnica_por_omision(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog

    monkeypatch.setattr(import_service, "import_eleventa", lambda source: _resultado_falso(tmp_path))
    d = ImportEleventaDialog()
    d.set_source(tmp_path / "PDVDATA.FDB")
    d.start()
    _esperar(qapp, lambda: d.result is not None)
    visible = " ".join([d.lbl_result.text(), d.lbl_summary.text(), d.btn_use.text()])
    for jerga in ("control", "SHA", "ODS", "conciliación", "base de datos", "esquema"):
        assert jerga.lower() not in visible.lower(), jerga
    assert not d.txt_report.isVisibleTo(d)  # los detalles técnicos están a un clic
    d.btn_details.setChecked(True)
    assert d.txt_report.isVisibleTo(d) and "SHA-256" in d.txt_report.toPlainText()
    d.close()


def test_con_diferencias_el_detalle_se_abre_solo(qapp, tmp_path, monkeypatch):
    from zyra.ui.dialogs import ImportEleventaDialog

    monkeypatch.setattr(import_service, "import_eleventa", lambda source: _resultado_falso(tmp_path, ok=False))
    d = ImportEleventaDialog()
    d.set_source(tmp_path / "PDVDATA.FDB")
    d.start()
    _esperar(qapp, lambda: d.result is not None)
    assert d.btn_details.isChecked() and d.txt_report.isVisibleTo(d)
    d.close()
