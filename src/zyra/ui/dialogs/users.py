"""Alta de usuarios, edición de sus datos y cambio de PIN.

Antes la pestaña de Usuarios decía "el alta se hace desde código": el dueño no
tenía forma de darle acceso a un empleado nuevo sin un programador.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, SPACE
from zyra.data.models.users import ROLE_ADMIN, ROLE_CASHIER
from zyra.services import auth_service
from zyra.services.auth_service import AuthError, PermissionDenied
from zyra.ui.helpers import label
from zyra.ui.widgets import (
    ChipButton,
    FormInput,
    PinInput,
    PrimaryButton,
    SecondaryButton,
    UpperLineEdit,
)


class UserDialog(QDialog):
    """Dar de alta a alguien que va a usar la caja."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.created_id: int | None = None
        self.setWindowTitle("Nuevo usuario")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])

        layout.addWidget(label("Nuevo usuario", role="title"))
        intro = label("Cada persona con su propio PIN: así cada venta y cada corte quedan firmados.", role="subtitle")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_name = UpperLineEdit("EJ: JUANA")
        self.inp_pin = PinInput()
        self.inp_pin_confirm = PinInput()
        form.addRow("Nombre:", self.inp_name)
        form.addRow("PIN (4 dígitos):", self.inp_pin)
        form.addRow("Confirmar PIN:", self.inp_pin_confirm)
        layout.addLayout(form)

        # Correo y contraseña sólo para administradores: es lo que les deja
        # recuperar su PIN sin molestar al dueño. Un cajero opera con PIN.
        self.admin_extra = QWidget()
        extra = QFormLayout(self.admin_extra)
        extra.setContentsMargins(0, 0, 0, 0)
        extra.setSpacing(SPACE[3])
        self.inp_email = FormInput("correo@ejemplo.com (opcional)")
        self.inp_password = FormInput("Al menos 8, con letras y números")
        self.inp_password.setEchoMode(QLineEdit.Password)
        extra.addRow("Correo:", self.inp_email)
        extra.addRow("Contraseña:", self.inp_password)
        self.admin_extra.setVisible(False)
        layout.addWidget(self.admin_extra)

        layout.addWidget(label("¿QUÉ PUEDE HACER?", role="overline"))
        roles = QHBoxLayout()
        roles.setSpacing(SPACE[2])
        self._group = QButtonGroup(self)
        self.chip_cashier = ChipButton("Cajero", "venta")
        self.chip_admin = ChipButton("Administrador", "llave")
        for chip in (self.chip_cashier, self.chip_admin):
            self._group.addButton(chip)
            roles.addWidget(chip)
        self.chip_cashier.setChecked(True)
        self.chip_cashier.toggled.connect(self._update_role_hint)
        layout.addLayout(roles)

        self.lbl_role = label("", role="caption")
        self.lbl_role.setWordWrap(True)
        layout.addWidget(self.lbl_role)

        self.lbl_error = label("", role="caption")
        self.lbl_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setVisible(False)
        layout.addWidget(self.lbl_error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("Crear usuario", "agregar")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        self._update_role_hint()
        self.inp_name.setFocus()

    def _update_role_hint(self) -> None:
        self.admin_extra.setVisible(self.chip_admin.isChecked())
        if self.chip_cashier.isChecked():
            self.lbl_role.setText(
                "Puede cobrar, abrir y cerrar su caja y anotar fiados. No puede ingresar mercancía, "
                "cambiar precios, ver utilidades ni borrar gastos."
            )
        else:
            self.lbl_role.setText(
                "Puede todo: inventario, precios, reportes, gastos, cortes y usuarios. "
                "Dáselo sólo a gente de confianza. Con correo y contraseña podrá "
                "recuperar su PIN solo si lo olvida."
            )

    def _save(self) -> None:
        pin = self.inp_pin.text()
        if pin != self.inp_pin_confirm.text():
            self._show_error("Los dos PIN no coinciden.")
            self.inp_pin_confirm.clear()
            self.inp_pin_confirm.setFocus()
            return
        role = ROLE_ADMIN if self.chip_admin.isChecked() else ROLE_CASHIER
        try:
            self.created_id = auth_service.create_user(
                self.inp_name.text(),
                pin,
                role,
                email=self.inp_email.text() if self.chip_admin.isChecked() else "",
                password=self.inp_password.text() if self.chip_admin.isChecked() else "",
            )
        except AuthError as exc:
            self._show_error(str(exc))
            return
        self.accept()

    def _show_error(self, message: str) -> None:
        self.lbl_error.setText(message)
        self.lbl_error.setVisible(True)


class ChangePinDialog(QDialog):
    """Cambiar el PIN de un usuario. El dueño/administrador no necesita el actual."""

    def __init__(self, user_id: int, user_name: str, parent=None):
        super().__init__(parent)
        self.user_id = user_id
        self.setWindowTitle(f"Cambiar PIN — {user_name}")
        self.setMinimumWidth(420)

        session = auth_service.current()
        self._needs_current = session is not None and session.user_id == user_id and not session.is_admin

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])
        heading = label(f"PIN de {user_name.title()}", role="title")
        heading.setWordWrap(True)
        layout.addWidget(heading)

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_current = PinInput()
        if self._needs_current:
            form.addRow("PIN actual:", self.inp_current)
        self.inp_new = PinInput()
        self.inp_confirm = PinInput()
        form.addRow("PIN nuevo:", self.inp_new)
        form.addRow("Repítelo:", self.inp_confirm)
        layout.addLayout(form)

        hint = label("No se aceptan PIN obvios como 1234, 0000 o 1111.", role="caption")
        layout.addWidget(hint)

        self.lbl_error = label("", role="caption")
        self.lbl_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setVisible(False)
        layout.addWidget(self.lbl_error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("Guardar PIN", "llave")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        (self.inp_current if self._needs_current else self.inp_new).setFocus()

    def _save(self) -> None:
        if self.inp_new.text() != self.inp_confirm.text():
            self.lbl_error.setText("Los dos PIN nuevos no coinciden.")
            self.lbl_error.setVisible(True)
            return
        try:
            auth_service.change_pin(
                self.user_id,
                self.inp_new.text(),
                current_pin=self.inp_current.text() if self._needs_current else None,
            )
        except AuthError as exc:
            self.lbl_error.setText(str(exc))
            self.lbl_error.setVisible(True)
            return
        self.accept()


class EditUserDialog(QDialog):
    """Datos de una persona: nombre de usuario, nombre completo, correo y teléfono.

    Cambiar el nombre de usuario o el correo pide la contraseña de quien hace el cambio, porque de ellos depende poder
    entrar y recuperar el PIN.
    """

    def __init__(self, user_id: int, parent=None):
        super().__init__(parent)
        self.user_id = user_id
        details = auth_service.user_details(user_id)
        self.setWindowTitle(f"Datos de {details['name'].title()}")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[6], SPACE[6], SPACE[6], SPACE[6])
        layout.setSpacing(SPACE[4])
        layout.addWidget(label(f"Datos de {details['name'].title()}", role="title"))

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        self.inp_name = UpperLineEdit(details["name"])
        self.inp_name.setMaxLength(120)
        self.inp_full_name = FormInput("Opcional")
        self.inp_full_name.setText(details["full_name"])
        self.inp_email = FormInput("Opcional para cajeros")
        self.inp_email.setText(details["email"])
        self.inp_phone = FormInput("Opcional")
        self.inp_phone.setText(details["phone"])
        form.addRow("Nombre de usuario:", self.inp_name)
        form.addRow("Nombre completo:", self.inp_full_name)
        form.addRow("Correo:", self.inp_email)
        form.addRow("Teléfono:", self.inp_phone)
        layout.addLayout(form)

        self.inp_password = FormInput("Su contraseña de cuenta")
        self.inp_password.setEchoMode(QLineEdit.Password)
        confirm = QFormLayout()
        confirm.addRow("Su contraseña:", self.inp_password)
        layout.addLayout(confirm)
        hint = label("Para confirmar los cambios use la contraseña de su cuenta, no el PIN de la caja.", role="caption")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.lbl_error = label("", role="caption")
        self.lbl_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_error.setWordWrap(True)
        self.lbl_error.setVisible(False)
        layout.addWidget(self.lbl_error)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = SecondaryButton("Cancelar")
        cancel.clicked.connect(self.reject)
        save = PrimaryButton("Guardar cambios")
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        self.inp_name.setFocus()

    def _save(self) -> None:
        try:
            auth_service.update_user(
                self.user_id,
                name=self.inp_name.text(),
                full_name=self.inp_full_name.text(),
                email=self.inp_email.text(),
                phone=self.inp_phone.text(),
                confirm_password=self.inp_password.text(),
            )
        except (AuthError, PermissionDenied) as exc:
            self.lbl_error.setText(str(exc))
            self.lbl_error.setVisible(True)
            self.inp_password.clear()
            self.inp_password.setFocus()
            return
        self.accept()
