"""Respaldo y restauración.

El escenario que estas pruebas protegen: el dueño cambia de computadora y pasa
todo su negocio en un archivo. Si esto falla, pierde años de historial.
"""

from __future__ import annotations

import zipfile

import pytest

from zyra.services import auth_service, backup_service, catalog_service
from zyra.services.backup_service import BackupError


@pytest.fixture()
def negocio(catalog, tmp_path):
    """Un negocio con datos y una 'USB' donde respaldar."""
    usb = tmp_path / "usb"
    usb.mkdir()
    return usb


def test_crear_respaldo_produce_un_archivo_valido(catalog, negocio):
    destino = backup_service.create_backup(destination=negocio / "respaldo")

    assert destino.exists()
    assert destino.suffix == ".zyrabak"
    valido, _ = backup_service.verify(destino)
    assert valido


def test_el_respaldo_trae_manifiesto_base_y_ajustes(catalog, negocio):
    destino = backup_service.create_backup(destination=negocio / "r")

    with zipfile.ZipFile(destino) as bundle:
        contenido = bundle.namelist()
    assert "manifiesto.json" in contenido
    assert "zyra.db" in contenido
    assert "settings.json" in contenido


def test_el_manifiesto_describe_el_contenido(catalog, negocio):
    destino = backup_service.create_backup(destination=negocio / "r", note="PRUEBA")

    manifiesto = backup_service.read_manifest(destino)
    assert manifiesto.app_version
    assert manifiesto.note == "PRUEBA"
    assert manifiesto.table_counts["products"] == 2
    assert "2 productos" in manifiesto.summary()


def test_migrar_de_una_pc_a_otra(catalog, negocio, tmp_path, monkeypatch):
    """El caso real: computadora nueva, base vacía, restaurar y seguir."""
    catalog.quick_create("ARTICULO UNICO DE ESTA PC", 55.0, cost_price=30.0)
    original = catalog.list_products()
    respaldo = backup_service.create_backup(destination=negocio / "tienda")

    # Otra computadora: otra carpeta de datos, base recién creada.
    from zyra.data.database import reset_db

    otra_pc = tmp_path / "pc2"
    otra_pc.mkdir()
    monkeypatch.setenv("ZYRA_DATA_DIR", str(otra_pc))
    reset_db(f"sqlite:///{otra_pc / 'zyra.db'}")
    assert catalog_service.list_products() == []

    backup_service.restore_backup(respaldo)

    restaurado = catalog_service.list_products()
    assert len(restaurado) == len(original)
    assert any(p.name == "ARTICULO UNICO DE ESTA PC" for p in restaurado)


def test_las_credenciales_viajan_con_el_respaldo(catalog, negocio, tmp_path, monkeypatch):
    """Si los usuarios no viajaran, nadie podría entrar en la PC nueva."""
    respaldo = backup_service.create_backup(destination=negocio / "tienda")

    from zyra.data.database import reset_db

    otra_pc = tmp_path / "pc2"
    otra_pc.mkdir()
    monkeypatch.setenv("ZYRA_DATA_DIR", str(otra_pc))
    reset_db(f"sqlite:///{otra_pc / 'zyra.db'}")
    auth_service.logout()
    backup_service.restore_backup(respaldo)

    assert auth_service.login("ADMIN", "1234").is_admin


def test_un_respaldo_corrupto_se_rechaza(catalog, negocio):
    """Un byte cambiado en la USB no debe restaurarse a medias."""
    respaldo = backup_service.create_backup(destination=negocio / "r")
    datos = bytearray(respaldo.read_bytes())
    datos[len(datos) // 2] ^= 0xFF
    respaldo.write_bytes(bytes(datos))

    valido, motivo = backup_service.verify(respaldo)

    assert not valido
    assert "dañado" in motivo
    with pytest.raises(BackupError):
        backup_service.restore_backup(respaldo)


def test_un_archivo_que_no_es_respaldo_se_rechaza(catalog, negocio):
    impostor = negocio / "vacaciones.zyrabak"
    impostor.write_text("esto es un archivo cualquiera")

    valido, motivo = backup_service.verify(impostor)

    assert not valido
    assert "dañado" in motivo or "no parece" in motivo


def test_un_respaldo_truncado_se_rechaza(catalog, negocio):
    """Copiar a una USB que se desconecta a medias deja el archivo cortado."""
    respaldo = backup_service.create_backup(destination=negocio / "r")
    datos = respaldo.read_bytes()
    respaldo.write_bytes(datos[: len(datos) // 2])

    valido, _ = backup_service.verify(respaldo)

    assert not valido


def test_no_se_restaura_un_formato_mas_nuevo(catalog, negocio):
    """Una versión vieja de Zyra no debe intentar leer un respaldo futuro."""
    import json

    respaldo = backup_service.create_backup(destination=negocio / "r")
    manifiesto = backup_service.read_manifest(respaldo)

    from dataclasses import asdict

    datos = asdict(manifiesto)
    datos["format_version"] = 99
    nuevo = negocio / "futuro.zyrabak"
    with zipfile.ZipFile(respaldo) as origen, zipfile.ZipFile(nuevo, "w") as destino:
        for item in origen.namelist():
            if item == "manifiesto.json":
                destino.writestr(item, json.dumps(datos))
            else:
                destino.writestr(item, origen.read(item))

    valido, motivo = backup_service.verify(nuevo)

    assert not valido
    assert "más nuevo" in motivo


def _entrar_como_dueno() -> None:
    from zyra.data.database import session_scope
    from zyra.data.models import User
    from zyra.data.models.users import ROLE_OWNER

    with session_scope() as db:
        dueno = User(name="DUENA", role=ROLE_OWNER)
        dueno.set_pin("5829")
        db.add(dueno)
    auth_service.logout()
    auth_service.login("DUENA", "5829")


def test_restaurar_deja_un_respaldo_de_seguridad(catalog, negocio):
    """Restaurar el archivo equivocado es un error de un clic."""
    respaldo = backup_service.create_backup(destination=negocio / "r")
    _entrar_como_dueno()
    antes = len(backup_service.list_backups())

    backup_service.restore_backup(respaldo)

    posteriores = backup_service.list_backups()
    assert len(posteriores) > antes
    assert any(b.name.startswith("auto_") for b in posteriores)


def test_el_respaldo_automatico_no_se_repite_el_mismo_dia(catalog):
    primero = backup_service.auto_backup()
    segundo = backup_service.auto_backup()

    assert primero is not None
    assert segundo is None, "no debe hacer dos respaldos automáticos el mismo día"


def test_la_retencion_no_borra_los_respaldos_manuales(catalog):
    """Un respaldo que hizo el usuario es una decisión suya."""
    from zyra.data.storage import LocalStorage

    backup_service.create_backup(note="Antes de subir precios")
    backup_service.auto_backup()

    backup_service.prune_backups(keep=0)

    quedan = [b.name for b in LocalStorage().list()]
    assert any(n.startswith("zyra_") for n in quedan)
    assert not any(n.startswith("auto_") for n in quedan)


def test_optimizar_no_pierde_datos(catalog):
    antes = len(catalog.list_products())

    backup_service.optimize_database()

    assert len(catalog.list_products()) == antes


def test_estadisticas_reportan_una_base_sana(catalog):
    stats = backup_service.database_stats()

    assert stats["sana"] is True
    assert stats["filas"]["products"] == 2


def test_un_administrador_no_puede_restaurar(catalog, negocio):
    """Restaurar reemplaza todo el negocio: es decisión del dueño."""
    from zyra.services.auth_service import PermissionDenied

    respaldo = backup_service.create_backup(destination=negocio / "r")

    with pytest.raises(PermissionDenied):
        backup_service.restore_backup(respaldo)


def test_sin_sesion_no_se_restaura_sobre_un_negocio_con_usuarios(catalog, negocio):
    from zyra.services.auth_service import PermissionDenied

    respaldo = backup_service.create_backup(destination=negocio / "r")
    auth_service.logout()

    with pytest.raises(PermissionDenied):
        backup_service.restore_backup(respaldo)
