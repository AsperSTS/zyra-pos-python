"""Modo DEBUG de layout: la capa no mueve nada, marca lo que se corta y se apaga bien."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

from zyra.ui.debug import layout as debug_layout
from zyra.ui.debug.dump import DEMO_LOGIN, settle
from zyra.ui.debug.overflow import DEBUG_PREFIX, collect_overflow, find_overflow


@pytest.fixture()
def debugger(qapp):
    instance = debug_layout.LayoutDebugger(qapp)
    yield instance
    instance.uninstall()


@pytest.fixture()
def ventana(db, qapp):
    from zyra.data.demo_year import seed_year
    from zyra.services import auth_service
    from zyra.ui.main_window import MainWindow
    from zyra.ui.style import apply_palette

    apply_palette(qapp)
    seed_year(days=365, seed=11)
    auth_service.login(*DEMO_LOGIN)
    window = MainWindow()
    # Mismo orden que test_ui_layout: si se redimensiona antes de mostrar, la pantalla de
    # pruebas (800 px) recorta la ventana por debajo de su mínimo.
    window.showNormal()
    window.resize(1280, 720)
    window.show()
    settle(qapp)
    yield window
    window.close()


def _geometry(window: QWidget) -> list:
    return [
        (w.objectName(), type(w).__name__, w.geometry().getRect(), w.isVisible())
        for w in window.findChildren(QWidget)
        if not w.objectName().startswith(DEBUG_PREFIX)
    ]


def test_la_capa_no_mueve_ningun_elemento(ventana, debugger, qapp):
    geometria_antes = _geometry(ventana)
    problemas_antes = find_overflow(ventana)
    pixeles_apagado = ventana.grab().toImage()

    debugger.set_enabled(True)
    settle(qapp)
    assert _geometry(ventana) == geometria_antes
    assert find_overflow(ventana) == problemas_antes

    debugger.set_enabled(False)
    settle(qapp)
    # Apagada, la capa no deja ni una pincelada.
    assert ventana.grab().toImage() == pixeles_apagado


def test_marca_el_texto_que_se_corta(qapp, debugger):
    dialogo = QDialog()
    texto = QLabel("Texto que no cabe en esta cajita de prueba", dialogo)
    texto.setGeometry(4, 4, 60, 20)
    dialogo.resize(200, 120)
    dialogo.show()
    settle(qapp)

    debugger.set_enabled(True)
    settle(qapp)
    capa = dialogo.findChild(debug_layout.LayoutOverlay, debug_layout.OVERLAY_NAME, Qt.FindDirectChildrenOnly)
    assert capa is not None
    assert [f.widget for f in capa.problems] == [texto]
    assert [f.widget for f in collect_overflow(dialogo)] == [texto]
    assert find_overflow(dialogo) == [f"texto cortado: «{texto.text()[:50]}»"]
    dialogo.close()


def test_ctrl_shift_d_enciende_y_apaga_la_capa(qapp, debugger):
    ventana = QWidget()
    ventana.show()
    combinacion = Qt.ControlModifier | Qt.ShiftModifier

    QApplication.sendEvent(ventana, QKeyEvent(QEvent.KeyPress, Qt.Key_D, combinacion))
    assert debugger.enabled

    QApplication.sendEvent(ventana, QKeyEvent(QEvent.KeyPress, Qt.Key_D, combinacion))
    assert not debugger.enabled

    # Sin Shift no es el atajo: no debe encender nada.
    QApplication.sendEvent(ventana, QKeyEvent(QEvent.KeyPress, Qt.Key_D, Qt.ControlModifier))
    assert not debugger.enabled
    ventana.close()


def test_en_el_binario_compilado_no_hay_modo_debug(qapp, monkeypatch):
    monkeypatch.setattr(debug_layout, "is_frozen", lambda: True)
    monkeypatch.setenv(debug_layout.ENV_VAR, "1")
    assert debug_layout.install(qapp, start_enabled=True) is None


def test_variable_de_entorno_lo_enciende_al_arrancar(qapp, monkeypatch):
    monkeypatch.setenv(debug_layout.ENV_VAR, "1")
    instalado = debug_layout.install(qapp)
    try:
        assert instalado is not None
        assert instalado.enabled
    finally:
        instalado.uninstall()


def test_la_ficha_dice_tamano_real_y_ruta(qapp):
    dialogo = QDialog()
    texto = QLabel("Hola", dialogo)
    texto.setObjectName("saludo")
    texto.setGeometry(0, 0, 60, 20)
    dialogo.resize(200, 120)
    dialogo.show()
    settle(qapp)

    ficha = debug_layout.describe(texto, dialogo)
    assert "QLabel#saludo" in ficha
    assert "tamaño 60×20" in ficha
    assert "QDialog > QLabel#saludo" in ficha
    dialogo.close()
