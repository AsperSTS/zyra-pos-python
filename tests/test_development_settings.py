"""Entrada demo aislada y preferencias cerradas, con fallos recuperables."""
from __future__ import annotations

import json

import pytest

from zyra.app import build_parser, configure_runtime
from zyra.config.paths import ENV_DATA_DIR, _platform_data_dir, demo_mode, project_root
from zyra.config.settings import PRESET_OPTIONS, Settings, get_settings


def test_demo_ignora_las_rutas_heredadas_del_negocio(monkeypatch):
    monkeypatch.setenv(ENV_DATA_DIR, "/tmp/negocio-real")
    monkeypatch.setenv("ZYRA_DATABASE_URL", "sqlite:////tmp/negocio-real.db")
    monkeypatch.setenv("ZYRA_DEMO_MODE", "")
    configure_runtime(build_parser().parse_args(["--demo-anio"]))
    import os

    assert os.environ[ENV_DATA_DIR] == str(project_root() / ".zyra-demo-anio")
    assert "ZYRA_DATABASE_URL" not in os.environ
    assert demo_mode() == "year"


def test_demo_no_puede_apuntar_a_la_carpeta_normal(monkeypatch):
    monkeypatch.setenv("ZYRA_DEMO_MODE", "")
    args = build_parser().parse_args(["--demo-anio", "--data-dir", str(_platform_data_dir())])
    with pytest.raises(ValueError, match="distinta"):
        configure_runtime(args)


@pytest.mark.parametrize("payload", [[], None, "texto", 42, {"session_timeout_minutes": 17},
    {"session_timeout_minutes": "15", "auto_backup": "false"},
    {"checkpoint_minutes": -1, "dashboard_refresh_seconds": 0},
    {"low_stock_default": True, "window_width": -200}])
def test_ajustes_invalidos_se_recuperan_con_defaults(tmp_path, payload):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(payload))
    settings = Settings.load(path)
    assert settings.session_timeout_minutes == 0
    assert settings.checkpoint_minutes == 5
    assert settings.dashboard_refresh_seconds == 60
    assert settings.low_stock_default == 5
    assert settings.auto_backup is True
    assert settings.window_width == 0


@pytest.mark.parametrize("key", PRESET_OPTIONS)
def test_solo_se_guardan_las_opciones_permitidas(tmp_path, key):
    settings = Settings.load(tmp_path / "settings.json")
    before = settings._path.read_bytes()
    setattr(settings, key, 17)
    with pytest.raises(ValueError):
        settings.save()
    assert settings._path.read_bytes() == before


def test_fallo_de_escritura_conserva_la_configuracion(tmp_path, monkeypatch):
    settings = Settings.load(tmp_path / "settings.json")
    before = settings._path.read_bytes()
    settings.business_name = "CAMBIO"

    def fail(*_args):
        raise OSError("disco simulado")

    monkeypatch.setattr("zyra.config.settings.os.replace", fail)
    with pytest.raises(OSError):
        settings.save()
    assert settings._path.read_bytes() == before
    assert not list(tmp_path.glob(".settings-*"))


def test_controles_cerrados_y_guardado_sin_mutar_si_falla(as_admin, qapp, monkeypatch):
    from zyra.ui.views.settings import SettingsView

    view = SettingsView()
    view.refresh()
    for name in ("timeout", "checkpoint", "low_stock", "keep", "refresh"):
        assert not getattr(view, f"cmb_{name}").isEditable()
    view.cmb_timeout.setCurrentIndex(view.cmb_timeout.findData(30))
    monkeypatch.setattr("zyra.ui.views.settings.inform", lambda *_: None)
    view.save()
    assert get_settings().session_timeout_minutes == 30
    assert Settings.load().session_timeout_minutes == 30
    view.cmb_timeout.setCurrentIndex(view.cmb_timeout.findData(60))
    monkeypatch.setattr("zyra.ui.views.settings.error", lambda *_: None)
    monkeypatch.setattr(Settings, "save", lambda *_: (_ for _ in ()).throw(OSError("fallo")))
    view.save()
    assert get_settings().session_timeout_minutes == 30
    view.deleteLater()


def test_login_demo_muestra_la_duena_y_el_pin(db, qapp, monkeypatch):
    from zyra.data.demo_year import seed_year
    from zyra.ui.dialogs.login import LoginDialog

    seed_year(days=2)
    monkeypatch.setenv("ZYRA_DEMO_MODE", "year")
    dialog = LoginDialog()
    assert dialog.cmb_user.currentData() == "ROSA"
    assert "5829" in dialog.hint.text()
    dialog.deleteLater()


def test_dashboard_demo_abre_el_anio_y_aplica_el_intervalo(db, qapp, monkeypatch):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.views.dashboard import DashboardView

    seed_year(days=2)
    auth_service.login("ROSA", "5829")
    monkeypatch.setenv("ZYRA_DEMO_MODE", "year")
    view = DashboardView()
    get_settings().dashboard_refresh_seconds = 30
    view.on_enter()
    from test_ui_layout import _pump

    _pump(qapp)
    assert view._period == "anio"
    assert view.segmented.current() == "anio"
    assert view._timer.interval() == 30000
    assert "DEMO" in view.lbl_date.text()
    view.on_leave()
    view.deleteLater()
