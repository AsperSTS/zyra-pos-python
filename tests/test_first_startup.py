"""Arranque real en procesos separados para no reutilizar sesión ni QApplication."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = '''
import sys
from PySide6.QtCore import QTimer
from zyra.ui import dialogs
from zyra.ui.main_window import MainWindow
from zyra.services import auth_service, setup_service
from zyra.data.database import get_db
from zyra.data.models import User
from zyra.config.settings import get_settings
from zyra import app
original = dialogs.OnboardingDialog
mode, destination = sys.argv[1:]

class ScriptedWizard(original):
    def __init__(self):
        super().__init__()
        QTimer.singleShot(0, self.proceed)

    def proceed(self):
        assert setup_service.is_first_run()
        assert auth_service.current() is None
        if mode == 'cancel':
            self.reject()
            return
        self.choice_new.click()
        self.inp_business.setText('NEGOCIO NUEVO')
        self.inp_user.setText('ROSA')
        self._next_business()
        self.inp_email.setText('rosa@ejemplo.com')
        self.inp_password.setText('tienda2026')
        self.inp_password2.setText('tienda2026')
        self._next_account()
        self.inp_pin.setText('5829')
        self.inp_pin2.setText('5829')

dialogs.OnboardingDialog = ScriptedWizard
shown = []
original_show = MainWindow.show

def show(window):
    shown.append(True)
    original_show(window)
    QTimer.singleShot(200, window.close)

MainWindow.show = show
assert app.main(['--data-dir', destination]) == 0
with get_db().session() as db:
    users = db.query(User).all()
    if mode == 'cancel':
        assert users == [] and shown == []
        assert auth_service.current() is None
    else:
        assert len(users) == 1 and users[0].name == 'ROSA'
        assert users[0].role == 'owner' and users[0].check_pin('5829')
        assert users[0].check_password('tienda2026')
        assert shown == [True] and get_settings().business_name == 'NEGOCIO NUEVO'
'''


@pytest.mark.parametrize("mode", ["cancel", "create"])
def test_arranque_sin_admin_predeterminado(tmp_path, mode):
    env = dict(os.environ)
    env.pop("ZYRA_DATABASE_URL", None)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    result = subprocess.run([sys.executable, "-c", SCRIPT, mode, str(tmp_path / mode)],
                            env=env, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
