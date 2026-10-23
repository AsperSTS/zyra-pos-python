"""Pantalla de acceso.

Usuario y PIN de 4 dígitos, no contraseña: en una caja se teclea decenas de
veces al día, muchas veces con teclado numérico y con el cliente esperando.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from zyra.config.paths import demo_mode
from zyra.config.theme import BRAND_700, DANGER, SPACE
from zyra.services import auth_service
from zyra.services.auth_service import AuthError, Session
from zyra.ui.helpers import label
from zyra.ui.widgets import Card, GhostButton, PrimaryButton, StyledCombo


class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.session: Session | None = None
        self.setWindowTitle("Entrar a Zyra")
        self.setMinimumWidth(400)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[8], SPACE[8], SPACE[8], SPACE[6])
        layout.setSpacing(SPACE[4])

        brand = label("ZYRA")
        brand.setAlignment(Qt.AlignCenter)
        brand.setStyleSheet(
            f"font-size:32px; font-weight:600; letter-spacing:6px; color:{BRAND_700};"
        )
        layout.addWidget(brand)

        subtitle = label("Punto de Venta", role="subtitle")
        subtitle.setAlignment(Qt.AlignCenter)
        layout.addWidget(subtitle)
        layout.addSpacing(SPACE[4])

        card = Card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        card_layout.setSpacing(SPACE[3])

        card_layout.addWidget(label("USUARIO", role="overline"))
        self.cmb_user = StyledCombo()
        self._load_users()
        card_layout.addWidget(self.cmb_user)

        card_layout.addWidget(label("PIN", role="overline"))
        # Import local: PinInput vive en widgets, que importa el tema completo.
        from zyra.ui.widgets import PinInput

        self.inp_pin = PinInput()
        # Con 4 dígitos completos entra solo: un botón más sería un clic de más
        # cientos de veces al día.
        self.inp_pin.completed.connect(lambda _pin: self._attempt())
        self.inp_pin.returnPressed.connect(self._attempt)
        card_layout.addWidget(self.inp_pin)

        self.lbl_error = label("", role="caption")
        self.lbl_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_error.setAlignment(Qt.AlignCenter)
        self.lbl_error.setVisible(False)
        card_layout.addWidget(self.lbl_error)

        layout.addWidget(card)

        actions = QHBoxLayout()
        self.btn_enter = PrimaryButton("Entrar", "flecha_derecha")
        self.btn_enter.setDefault(True)
        self.btn_enter.clicked.connect(self._attempt)
        actions.addWidget(self.btn_enter)
        layout.addLayout(actions)

        self.hint = label("", role="caption")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        self._show_default_hint()

        from zyra.services import setup_service

        if setup_service.can_recover_pin():
            forgot = GhostButton("¿Olvidó su PIN?")
            forgot.clicked.connect(self._recover)
            layout.addWidget(forgot, 0, Qt.AlignCenter)

        self.inp_pin.setFocus()

    def _load_users(self) -> None:
        # Sin crear un ADMIN si no hay usuarios: de eso se encarga el asistente
        # de primer arranque, que pide PIN propio.
        for user in auth_service.list_users():
            self.cmb_user.addItem(f"{user.name}  ·  {user.role_label}", user.name)

    def _show_default_hint(self) -> None:
        if demo_mode() == "year":
            self.hint.setText("DEMO · datos ficticios. Dueña: ROSA, PIN 5829. "
                              "Cajera: JUANA, PIN 5678. Sus cambios sólo afectan la demo.")
            index = self.cmb_user.findData("ROSA")
            if index >= 0:
                self.cmb_user.setCurrentIndex(index)
            return
        if auth_service.needs_initial_setup():
            self.hint.setText(
                f"Primer arranque: usuario ADMIN, PIN {auth_service.DEFAULT_ADMIN_PIN}. "
                "Cámbialo en cuanto entres."
            )
            self.hint.setStyleSheet(f"color:{DANGER};")

    def _recover(self) -> None:
        from zyra.ui.dialogs.recover_pin import RecoverPinDialog

        dialog = RecoverPinDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.user_name:
            return
        index = self.cmb_user.findData(dialog.user_name)
        if index >= 0:
            self.cmb_user.setCurrentIndex(index)
        self.lbl_error.setVisible(False)
        self.hint.setText("PIN cambiado. Ingrese con su PIN nuevo.")
        self.hint.setStyleSheet("")
        self.inp_pin.clear()
        self.inp_pin.setFocus()

    def _attempt(self) -> None:
        name = self.cmb_user.currentData() or self.cmb_user.currentText()
        pin = self.inp_pin.text()
        if len(pin) < 4:
            return

        try:
            self.session = auth_service.login(name, pin)
        except AuthError as exc:
            self.lbl_error.setText(str(exc))
            self.lbl_error.setVisible(True)
            self.inp_pin.clear()
            self.inp_pin.setFocus()
            return

        self.accept()
