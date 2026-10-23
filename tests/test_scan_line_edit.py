"""Lector de barras contra tecleo humano."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def test_texto_con_espacios_nunca_es_escaneo(qapp):
    """Teclear rápido "chile piquin" no debe tratarse como código de barras."""
    from zyra.ui.widgets.inputs import ScanLineEdit

    campo = ScanLineEdit()
    campo.setText("chile piquin")
    campo._intervals = [5, 5, 5, 5, 5, 5, 5, 5]  # tan rápido como un lector

    assert campo._looks_scanned() is False


def test_numeros_rapidos_si_son_escaneo(qapp):
    from zyra.ui.widgets.inputs import ScanLineEdit

    campo = ScanLineEdit()
    campo.setText("7501055300013")
    campo._intervals = [5] * 12

    assert campo._looks_scanned() is True


@pytest.mark.parametrize("terminator", [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab])
@pytest.mark.parametrize("code", ["7501055300013", "ABCD0012"])
def test_lector_completo_con_enter_numerico_o_tab(qapp, terminator, code):
    from zyra.ui.widgets.inputs import ScanLineEdit

    campo = ScanLineEdit()
    scanned, typed = [], []
    campo.scanned.connect(scanned.append)
    campo.submitted.connect(typed.append)
    campo.show()
    campo.activateWindow()
    campo.setFocus()
    qapp.processEvents()
    QTest.keyClicks(campo, code, delay=1)
    QTest.keyClick(campo, terminator)
    assert scanned == [code]
    assert typed == []
    campo.close()


def test_editar_codigo_no_reutiliza_la_velocidad_anterior(qapp):
    from zyra.ui.widgets.inputs import ScanLineEdit

    campo = ScanLineEdit()
    scanned, typed = [], []
    campo.scanned.connect(scanned.append)
    campo.submitted.connect(typed.append)
    QTest.keyClicks(campo, "7501055300013", delay=1)
    QTest.keyClick(campo, Qt.Key_Backspace)
    QTest.keyClick(campo, Qt.Key_A)
    QTest.keyClick(campo, Qt.Key_Return)
    assert not scanned
    assert typed == ["750105530001A"]


def test_tab_humano_cambia_el_foco(qapp):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from zyra.ui.widgets.inputs import FormInput, ScanLineEdit

    window = QWidget()
    layout = QVBoxLayout(window)
    scan, other = ScanLineEdit(), FormInput()
    layout.addWidget(scan)
    layout.addWidget(other)
    scanned = []
    scan.scanned.connect(scanned.append)
    window.show()
    window.activateWindow()
    scan.setFocus()
    qapp.processEvents()
    QTest.keyClicks(scan, "refresco", delay=70)
    QTest.keyClick(scan, Qt.Key_Tab)
    assert scanned == []
    assert other.hasFocus()
    window.close()
