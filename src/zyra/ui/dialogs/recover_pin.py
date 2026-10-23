"""¿Olvidaste tu PIN? Se recupera con el correo y la contraseña del dueño.

Sólo sirve para dueños y administradores que tengan contraseña. Un cajero que
olvida su PIN se lo pide al dueño (Configuración → Usuarios → llave).
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLineEdit, QVBoxLayout

from zyra.config.theme import DANGER, SPACE
from zyra.services import setup_service
from zyra.services.auth_service import AuthError
from zyra.ui.helpers import label
from zyra.ui.widgets import FormInput, PinInput, PrimaryButton, SecondaryButton


class RecoverPinDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        #: Usuario al que se le cambió el PIN, para seleccionarlo en el login.
        self.user_name: str | None = None
        self._saving = False
        self.setWindowTitle("Recuperar PIN")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[3])

        layout.addWidget(label("¿Olvidó su PIN?", role="title"))
        intro = label(
            "Escriba el correo y la contraseña de la cuenta del dueño y elija un PIN nuevo. "
            "Un cajero debe solicitar el cambio al dueño.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.inp_email = FormInput("tucorreo@ejemplo.com")
        self.inp_email.setMaxLength(254)
        self.inp_password = FormInput()
        self.inp_password.setMaxLength(256)
        self.inp_password.setEchoMode(QLineEdit.Password)
        self.inp_pin = PinInput()
        self.inp_pin2 = PinInput()
        self.inp_pin.completed.connect(lambda _p: self.inp_pin2.setFocus())
        self.inp_pin2.completed.connect(lambda _p: self._save())
        self.inp_email.returnPressed.connect(self.inp_password.setFocus)
        self.inp_password.returnPressed.connect(self.inp_pin.setFocus)
        form.addRow("Correo:", self.inp_email)
        form.addRow("Contraseña:", self.inp_password)
        form.addRow("PIN nuevo:", self.inp_pin)
        form.addRow("Confirmar PIN:", self.inp_pin2)
        layout.addLayout(form)

        self.lbl_error = label("", role="caption")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_error.setVisible(False)
        layout.addWidget(self.lbl_error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.btn_save = PrimaryButton("Cambiar PIN", "llave")
        self.btn_save.setAutoDefault(False)
        cancel.setAutoDefault(False)
        self.btn_save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        self.inp_email.setFocus()

    def _error(self, message: str) -> None:
        self.lbl_error.setTextFormat(Qt.PlainText)
        self.lbl_error.setText(message)
        self.inp_password.setAccessibleDescription(message)
        self.lbl_error.setVisible(True)

    def _save(self) -> None:
        if self._saving or self.result() == QDialog.DialogCode.Accepted:
            return
        if self.inp_pin.text() != self.inp_pin2.text():
            self.inp_pin2.clear()
            self.inp_pin2.setFocus()
            self._error("Los dos PIN no coinciden.")
            return
        self._saving = True
        self.btn_save.setEnabled(False)
        try:
            self.user_name = setup_service.recover_pin(
                self.inp_email.text(), self.inp_password.text(), self.inp_pin.text()
            )
        except AuthError as exc:
            self.inp_password.clear()
            self.inp_password.setFocus()
            self._error(str(exc))
            return
        except Exception as exc:
            logger.error("Error guardando la recuperación de PIN: {}", type(exc).__name__)
            self.inp_password.clear()
            self.inp_password.setFocus()
            self._error("No se pudo guardar el PIN. Reintenta cuando la carpeta de datos esté disponible.")
            return
        finally:
            self._saving = False
            self.btn_save.setEnabled(True)
        self.accept()

    def done(self, result: int) -> None:
        for widget in (self.inp_password, self.inp_pin, self.inp_pin2):
            widget.clear()
        super().done(result)
