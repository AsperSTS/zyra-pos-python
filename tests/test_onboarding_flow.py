"""Alta y recuperación completas por teclado sobre una instalación aislada."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from zyra.services import auth_service, setup_service
from zyra.ui.dialogs.login import LoginDialog
from zyra.ui.dialogs.onboarding import (
    PAGE_ACCOUNT,
    PAGE_BUSINESS,
    PAGE_PIN,
    OnboardingDialog,
)
from zyra.ui.dialogs.recover_pin import RecoverPinDialog


@pytest.fixture()
def wizard(db, qapp):
    dialog = OnboardingDialog()
    dialog.show()
    dialog.activateWindow()
    qapp.processEvents()
    yield dialog
    dialog.close()


def fill_account(dialog, qapp):
    dialog.choice_new.click()
    dialog.inp_business.setText("Abarrotes La Esperanza")
    dialog.inp_user.setText("rosa")
    dialog.inp_full_name.setText("Rosa Martínez")
    dialog.inp_user.setFocus()
    QTest.keyClick(dialog.inp_user, Qt.Key_Return)
    qapp.processEvents()
    assert dialog.pages.currentIndex() == PAGE_ACCOUNT
    dialog.inp_email.setText("rosa@ejemplo.com")
    dialog.inp_password.setText("tienda2026")
    dialog.inp_password2.setText("tienda2026")
    QTest.keyClick(dialog.inp_password2, Qt.Key_Return)
    qapp.processEvents()
    assert dialog.pages.currentIndex() == PAGE_PIN


def test_alta_por_teclado_y_login_con_pin_nuevo(wizard, qapp):
    fill_account(wizard, qapp)
    QTest.keyClicks(wizard.inp_pin, "5829")
    qapp.processEvents()
    assert wizard.inp_pin2.hasFocus()
    QTest.keyClicks(wizard.inp_pin2, "5829")
    assert wizard.result() == QDialog.DialogCode.Accepted
    assert wizard.session.role == "owner"
    assert wizard.inp_password.text() == wizard.inp_password2.text() == ""
    assert wizard.inp_pin.text() == wizard.inp_pin2.text() == ""
    auth_service.logout()
    login = LoginDialog()
    login.show()
    login.activateWindow()
    qapp.processEvents()
    QTest.keyClicks(login.inp_pin, "5829")
    assert login.result() == QDialog.DialogCode.Accepted
    assert login.session.name == "ROSA"
    login.close()


@pytest.mark.parametrize("page", [PAGE_BUSINESS, PAGE_ACCOUNT, PAGE_PIN])
def test_cancelar_no_crea_usuario_ni_conserva_secretos(wizard, qapp, page):
    fill_account(wizard, qapp)
    wizard._go(page)
    QTest.keyClick(wizard, Qt.Key_Escape)
    assert wizard.result() == QDialog.DialogCode.Rejected
    assert wizard.session is None
    assert auth_service.current() is None
    assert setup_service.is_first_run()
    assert not wizard.inp_password.text() and not wizard.inp_password2.text()
    assert not wizard.inp_pin.text() and not wizard.inp_pin2.text()


def test_errores_de_campos_indican_foco_y_no_avanzan(wizard, qapp):
    wizard.choice_new.click()
    QTest.keyClick(wizard.inp_business, Qt.Key_Return)
    assert wizard.pages.currentIndex() == PAGE_BUSINESS
    assert wizard.inp_business.hasFocus()
    assert "nombre" in wizard.inp_business.accessibleDescription()
    wizard.inp_business.setText("Abarrotes")
    wizard.inp_user.setText("rosa")
    wizard._next_business()
    wizard.inp_email.setText("correo inválido")
    wizard._next_account()
    assert wizard.pages.currentIndex() == PAGE_ACCOUNT
    assert wizard.inp_email.hasFocus()
    wizard.inp_email.setText("rosa@ejemplo.com")
    wizard.inp_password.setText("tienda2026")
    wizard.inp_password2.setText("distinta2026")
    wizard._next_account()
    assert wizard.inp_password2.hasFocus()
    assert "no coinciden" in wizard._errors[2].text()
    assert setup_service.is_first_run()


def test_pin_distinto_y_pin_debil_se_corrigen(wizard, qapp):
    fill_account(wizard, qapp)
    QTest.keyClicks(wizard.inp_pin, "5829")
    QTest.keyClicks(wizard.inp_pin2, "7391")
    assert "no coinciden" in wizard._errors[3].text()
    assert wizard.inp_pin2.hasFocus()
    assert setup_service.is_first_run()
    wizard.inp_pin.setText("1234")
    wizard.inp_pin2.setText("1234")
    assert "primeros" in wizard._errors[3].text()
    assert not wizard.inp_pin.text() and not wizard.inp_pin2.text()
    assert setup_service.is_first_run()


def test_error_de_guardado_no_revela_excepcion_y_permite_reintentar(wizard, qapp, monkeypatch):
    fill_account(wizard, qapp)
    original = setup_service.create_owner

    def fail(**kwargs):
        wizard._finish_new()  # No debe reentrar por señales o doble clic.
        raise OSError("RUTA_PRIVADA SQL_INTERNO")

    monkeypatch.setattr(setup_service, "create_owner", fail)
    wizard.inp_pin.setText("5829")
    wizard.inp_pin2.setText("5829")
    assert "SQL_INTERNO" not in wizard._errors[3].text()
    assert wizard.btn_create.isEnabled()
    assert setup_service.is_first_run()
    monkeypatch.setattr(setup_service, "create_owner", original)
    wizard.btn_create.click()
    assert wizard.result() == QDialog.DialogCode.Accepted
    wizard._finish_new()  # Un envío tardío no crea otro dueño.
    assert wizard.session.name == "ROSA"


@pytest.fixture()
def recovery(db, qapp):
    setup_service.create_owner("Abarrotes", "rosa", "rosa@ejemplo.com", "tienda2026", "5829")
    auth_service.logout()
    dialog = RecoverPinDialog()
    dialog.show()
    dialog.activateWindow()
    qapp.processEvents()
    yield dialog
    dialog.close()


def test_recuperacion_por_teclado_cambia_pin_sin_abrir_sesion(recovery, qapp):
    recovery.inp_email.setText("rosa@ejemplo.com")
    QTest.keyClick(recovery.inp_email, Qt.Key_Return)
    assert recovery.inp_password.hasFocus()
    QTest.keyClicks(recovery.inp_password, "tienda2026")
    QTest.keyClick(recovery.inp_password, Qt.Key_Return)
    assert recovery.inp_pin.hasFocus()
    QTest.keyClicks(recovery.inp_pin, "7391")
    QTest.keyClicks(recovery.inp_pin2, "7391")
    assert recovery.result() == QDialog.DialogCode.Accepted
    assert recovery.user_name == "ROSA"
    assert auth_service.current() is None
    assert not recovery.inp_password.text() and not recovery.inp_pin.text()
    assert auth_service.login("ROSA", "7391")


def test_cancelar_recuperacion_conserva_pin_anterior(recovery):
    recovery.inp_password.setText("tienda2026")
    recovery.inp_pin.setText("7391")
    QTest.keyClick(recovery, Qt.Key_Escape)
    assert not recovery.inp_password.text() and not recovery.inp_pin.text()
    assert recovery.user_name is None
    assert auth_service.login("ROSA", "5829")


def test_fallo_de_recuperacion_limpia_contrasena_y_permite_reintento(recovery, monkeypatch):
    original = setup_service.recover_pin

    def fail(*args):
        recovery._save()
        raise OSError("RUTA_PRIVADA SQL_INTERNO")

    monkeypatch.setattr(setup_service, "recover_pin", fail)
    recovery.inp_email.setText("rosa@ejemplo.com")
    recovery.inp_password.setText("tienda2026")
    recovery.inp_pin.setText("7391")
    recovery.inp_pin2.setText("7391")
    assert "SQL_INTERNO" not in recovery.lbl_error.text()
    assert not recovery.inp_password.text()
    assert recovery.btn_save.isEnabled()
    monkeypatch.setattr(setup_service, "recover_pin", original)
    recovery.inp_password.setText("tienda2026")
    recovery.btn_save.click()
    assert recovery.result() == QDialog.DialogCode.Accepted
