"""Logo del negocio (opcional)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from zyra.config.paths import data_dir
from zyra.config.settings import get_settings
from zyra.services import branding_service
from zyra.services.branding_service import BrandingError


def _imagen(path: Path, ancho=300, alto=200, formato="PNG", color="#2563EB") -> Path:
    imagen = QImage(ancho, alto, QImage.Format_ARGB32)
    imagen.fill(QColor(color))
    assert imagen.save(str(path), formato)
    return path


def test_sin_logo_por_omision(db):
    assert branding_service.logo_path() is None and branding_service.load_logo() is None
    assert get_settings().logo_file == ""


def test_cargar_un_logo_lo_copia_a_la_carpeta_de_datos(db, tmp_path, qapp):
    original = _imagen(tmp_path / "mi logo.png")
    destino = branding_service.set_logo(original)
    assert destino == data_dir() / "logo.png" and destino.is_file()
    assert branding_service.logo_path() == destino
    assert get_settings().logo_file == "logo.png"
    original.unlink()  # el original ya no hace falta: el logo se conserva
    assert branding_service.load_logo() is not None


def test_el_logo_se_conserva_al_reabrir_los_ajustes(db, tmp_path, qapp):
    from zyra.config.settings import reload_settings

    branding_service.set_logo(_imagen(tmp_path / "a.png"))
    assert reload_settings().logo_file == "logo.png"
    assert branding_service.logo_path() is not None


def test_una_imagen_grande_se_reduce_sin_deformarse(db, tmp_path, qapp):
    branding_service.set_logo(_imagen(tmp_path / "grande.png", 2000, 1000))
    imagen = branding_service.load_logo()
    assert max(imagen.width(), imagen.height()) == branding_service.MAX_SIDE
    assert imagen.width() == 2 * imagen.height()  # misma proporción


def test_acepta_jpg_y_otros_formatos_comunes(db, tmp_path, qapp):
    for nombre, formato in (("a.jpg", "JPG"), ("b.bmp", "BMP"), ("c.png", "PNG")):
        branding_service.set_logo(_imagen(tmp_path / nombre, formato=formato))
        assert branding_service.load_logo() is not None


@pytest.mark.parametrize("nombre,contenido,mensaje", [
    ("nada.png", None, "No se encontró"),
    ("doc.pdf", b"%PDF-1.4", "formato"),
    ("falso.png", b"esto no es una imagen", "No se pudo leer"),
])
def test_un_archivo_que_no_sirve_se_rechaza_con_un_mensaje_claro(db, tmp_path, nombre, contenido, mensaje):
    ruta = tmp_path / nombre
    if contenido is not None:
        ruta.write_bytes(contenido)
    with pytest.raises(BrandingError, match=mensaje):
        branding_service.set_logo(ruta)
    assert branding_service.logo_path() is None and get_settings().logo_file == ""


def test_una_imagen_diminuta_o_enorme_en_peso_se_rechaza(db, tmp_path, qapp, monkeypatch):
    with pytest.raises(BrandingError, match="demasiado pequeña"):
        branding_service.set_logo(_imagen(tmp_path / "chica.png", 8, 8))
    monkeypatch.setattr(branding_service, "MAX_BYTES", 10)
    with pytest.raises(BrandingError, match="pesa demasiado"):
        branding_service.set_logo(_imagen(tmp_path / "pesada.png"))


def test_un_logo_invalido_no_borra_el_anterior(db, tmp_path, qapp):
    branding_service.set_logo(_imagen(tmp_path / "bueno.png", color="#16A34A"))
    antes = branding_service.load_logo().pixelColor(5, 5).name()
    (tmp_path / "malo.png").write_bytes(b"no")
    with pytest.raises(BrandingError):
        branding_service.set_logo(tmp_path / "malo.png")
    assert branding_service.load_logo().pixelColor(5, 5).name() == antes


def test_quitar_el_logo(db, tmp_path, qapp):
    destino = branding_service.set_logo(_imagen(tmp_path / "a.png"))
    branding_service.remove_logo()
    assert branding_service.logo_path() is None and not destino.exists() and get_settings().logo_file == ""
    branding_service.remove_logo()  # quitarlo de nuevo no truena


def test_si_el_archivo_del_logo_desaparece_la_app_sigue(db, tmp_path, qapp):
    destino = branding_service.set_logo(_imagen(tmp_path / "a.png"))
    destino.unlink()
    assert branding_service.logo_path() is None and branding_service.load_logo() is None


# ── dónde se ve ──────────────────────────────────────────────────────────────────────────────


def test_la_barra_lateral_muestra_el_logo_y_vuelve_a_la_marca(as_admin, tmp_path, qapp):
    from zyra.ui.sidebar import Sidebar

    barra = Sidebar("Abarrotes Rosa")
    assert barra.lbl_mark.text() == "Z" and barra.lbl_mark.pixmap().isNull()
    branding_service.set_logo(_imagen(tmp_path / "a.png"))
    barra.refresh_brand()
    assert barra.lbl_mark.text() == "" and not barra.lbl_mark.pixmap().isNull()
    assert barra.lbl_mark.pixmap().width() <= 36 and barra.lbl_mark.pixmap().height() <= 36
    branding_service.remove_logo()
    barra.refresh_brand()
    assert barra.lbl_mark.text() == "Z"


def test_ajustes_carga_y_quita_el_logo_y_avisa_a_la_ventana(as_admin, tmp_path, qapp):
    from zyra.ui.main_window import MainWindow

    ventana = MainWindow()
    try:
        ajustes = ventana.views[8]
        assert not ajustes.btn_logo_remove.isEnabled() and ajustes.lbl_logo.text() == "Sin logo"
        assert ajustes.apply_logo(_imagen(tmp_path / "a.png"))
        assert ajustes.btn_logo_remove.isEnabled() and not ajustes.lbl_logo.pixmap().isNull()
        assert ventana.sidebar.lbl_mark.text() == ""  # la barra lateral se enteró sin reiniciar
        ajustes.remove_logo()
        assert ventana.sidebar.lbl_mark.text() == "Z" and ajustes.lbl_logo.text() == "Sin logo"
    finally:
        ventana.close()


def test_ajustes_rechaza_una_imagen_mala_con_un_aviso(as_admin, tmp_path, qapp, monkeypatch):
    from zyra.ui.views import settings as vista

    avisos = []
    monkeypatch.setattr(vista, "warn", lambda parent, titulo, texto: avisos.append((titulo, texto)))
    from zyra.ui.views.settings import SettingsView

    ajustes = SettingsView()
    malo = tmp_path / "malo.png"
    malo.write_bytes(b"no")
    assert not ajustes.apply_logo(malo)
    assert avisos and avisos[0][0] == "No se pudo usar la imagen"
    ajustes.close()


def test_guardar_ajustes_no_pierde_el_logo(as_admin, tmp_path, qapp, monkeypatch):
    from zyra.ui.views import settings as vista
    from zyra.ui.views.settings import SettingsView

    monkeypatch.setattr(vista, "inform", lambda *a, **k: None)
    branding_service.set_logo(_imagen(tmp_path / "a.png"))
    ajustes = SettingsView()
    ajustes.refresh()
    ajustes.save()
    assert get_settings().logo_file == "logo.png" and branding_service.logo_path() is not None
    ajustes.close()


def test_el_reporte_en_pdf_lleva_el_logo(as_admin, tmp_path, qapp):
    """Con logo el PDF es más grande (trae la imagen) y sigue siendo un PDF válido."""
    import datetime as dt

    from zyra.core.periods import window_for
    from zyra.services import business_report_service

    def generar(nombre):
        snapshot = business_report_service.capture(window_for("mes", dt.datetime.now()))
        destino = tmp_path / nombre
        business_report_service.export_pdf(snapshot, destino)
        return destino.read_bytes()

    sin = generar("sin.pdf")
    branding_service.set_logo(_imagen(tmp_path / "logo.png", 400, 400, color="#DC2626"))
    con = generar("con.pdf")
    assert sin[:5] == con[:5] == b"%PDF-" and len(con) > len(sin)
