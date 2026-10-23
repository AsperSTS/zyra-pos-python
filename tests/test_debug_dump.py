"""Volcado de pantallas del modo DEBUG: un PNG por captura y un reporte."""

from __future__ import annotations

from zyra.ui.debug.dump import DEMO_LOGIN, REPORT_NAME, dump_screens
from zyra.ui.debug.layout import LayoutDebugger


def test_el_volcado_guarda_un_png_por_captura_y_un_reporte(qapp, db, tmp_path):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.main_window import MainWindow
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    seed_year(days=365, seed=11)
    auth_service.login(*DEMO_LOGIN)
    window = MainWindow()
    debugger = LayoutDebugger(qapp)
    try:
        total = dump_screens(window, tmp_path, qapp, debugger, sizes=((1280, 720),), dialogs=True)
    finally:
        debugger.uninstall()
        window.close()

    capturas = sorted((tmp_path / "1280x720").glob("*.png"))
    # Nueve secciones, sus pestañas y las ventanas emergentes.
    assert len(capturas) >= 30
    assert all(path.stat().st_size > 1000 for path in capturas)
    reporte = (tmp_path / REPORT_NAME).read_text(encoding="utf-8")
    assert "== 1280×720" in reporte
    assert "Punto de Venta" in reporte
    assert "ventanas emergentes" in reporte
    assert reporte.rstrip().endswith(f"TOTAL: {total} desbordes")
