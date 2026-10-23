"""Asistente de primer arranque.

Aparece sólo con la base vacía. Ofrece dos caminos, en tarjetas grandes:

- **Empezar desde cero** → 3 pasos cortos: *Tu negocio*, *Tu cuenta*, *Tu PIN*.
  Cada paso pide pocas cosas y valida antes de avanzar, con el error junto al
  botón, no en una ventana aparte (que hay que cerrar y hace perder el hilo).
- **Tengo un respaldo** → elegir el `.zyrabak`, ver qué trae (negocio, fecha,
  cuántos productos y ventas) y restaurarlo.

Al terminar el alta, la sesión del dueño ya queda abierta: pedirle el PIN que
acaba de escribir sería un paso inútil.
"""

from __future__ import annotations

from pathlib import Path

from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, INK, NEUTRAL_500, SPACE, SUCCESS
from zyra.data.models.users import is_valid_email
from zyra.services import backup_service, import_service, setup_service
from zyra.services.auth_service import AuthError, Session
from zyra.services.backup_service import BackupError
from zyra.services.import_service import ImportError_
from zyra.ui.dialogs.import_eleventa import ImportEleventaPanel
from zyra.ui.helpers import label
from zyra.ui.widgets import (
    Card,
    FormInput,
    GhostButton,
    IconBadge,
    PinInput,
    PrimaryButton,
    SecondaryButton,
    UpperLineEdit,
    icon_label,
)

PAGE_WELCOME, PAGE_BUSINESS, PAGE_ACCOUNT, PAGE_PIN, PAGE_RESTORE, PAGE_IMPORT = range(6)
STEPS = 3


class ChoiceCard(QPushButton):
    """Una opción grande: ícono, título y explicación. Se pica o se da Enter."""

    def __init__(self, icon: str, title: str, detail: str, tone: str = "neutral", parent=None):
        super().__init__(parent)
        self.setObjectName("ChoiceCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(76)
        self.setAccessibleName(title)
        self.setAccessibleDescription(detail)

        row = QHBoxLayout(self)
        row.setContentsMargins(SPACE[5], SPACE[3], SPACE[5], SPACE[3])
        row.setSpacing(SPACE[4])
        row.addWidget(IconBadge(icon, tone, 44), 0, Qt.AlignVCenter)

        text = QVBoxLayout()
        text.setSpacing(2)
        heading = label(title)
        heading.setStyleSheet(f"font-size:16px; font-weight:600; color:{INK};")
        body = label(detail, role="caption")
        body.setWordWrap(True)
        text.addWidget(heading)
        text.addWidget(body)
        row.addLayout(text, 1)

        row.addWidget(icon_label("flecha_derecha", 20, INK), 0, Qt.AlignVCenter)

    def sizeHint(self):  # noqa: N802 - API de Qt
        hint = super().sizeHint()
        hint.setHeight(max(hint.height(), self.layout().sizeHint().height()))
        return hint


class OnboardingDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        #: Sesión del dueño recién creado. None si se restauró un respaldo.
        self.session: Session | None = None
        self.restored = False
        #: True si se importaron los datos de Eleventa antes de crear la cuenta del dueño.
        self.imported = False
        self._creating = False
        self._backup_path: Path | None = None

        self.setWindowTitle("Bienvenido a Zyra")
        self.setMinimumSize(600, 620)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[8], SPACE[6], SPACE[8], SPACE[6])
        layout.setSpacing(0)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        for builder in (
            self._build_welcome,
            self._build_business,
            self._build_account,
            self._build_pin,
            self._build_restore,
            self._build_import,
        ):
            self.pages.addWidget(builder())
        self._go(PAGE_WELCOME)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_welcome(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE[4])

        brand = label("ZYRA")
        brand.setStyleSheet(f"font-size:28px; font-weight:600; letter-spacing:6px; color:{INK};")
        column.addWidget(brand)
        column.addWidget(label("Bienvenido a Zyra", role="title"))
        intro = label(
            "La configuración inicial se realiza una sola vez. Seleccione cómo desea comenzar.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        column.addWidget(intro)
        column.addSpacing(SPACE[3])

        self.choice_new = ChoiceCard(
            "tienda",
            "Negocio nuevo",
            "Registre el negocio y la cuenta del dueño; el catálogo se captura después.",
            "lime",
        )
        self.choice_new.clicked.connect(lambda: self._go(PAGE_BUSINESS))
        column.addWidget(self.choice_new)

        self.choice_eleventa = ChoiceCard(
            "importar",
            "Importar desde Eleventa",
            "Traslada productos, existencias, ventas, devoluciones y cortes desde el archivo PDVDATA.FDB.",
        )
        self.choice_eleventa.clicked.connect(lambda: self._go(PAGE_IMPORT))
        column.addWidget(self.choice_eleventa)

        self.choice_backup = ChoiceCard(
            "respaldo",
            "Restaurar un respaldo de Zyra",
            "Recupera los datos desde un archivo .zyrabak de otra computadora.",
        )
        self.choice_backup.clicked.connect(lambda: self._go(PAGE_RESTORE))
        column.addWidget(self.choice_backup)

        column.addStretch()
        close = GhostButton("Salir")
        close.clicked.connect(self.reject)
        column.addWidget(close, 0, Qt.AlignLeft)
        return page

    def _step_page(self, step: int, title: str, subtitle: str) -> tuple[QWidget, QFormLayout, QHBoxLayout]:
        """Esqueleto común de los pasos: barra de avance, título, formulario, botones."""
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE[3])

        column.addWidget(label(f"PASO {step} DE {STEPS}", role="overline"))
        bar = QHBoxLayout()
        bar.setSpacing(SPACE[1])
        for index in range(1, STEPS + 1):
            segment = QFrame()
            segment.setObjectName("StepDone" if index <= step else "StepTodo")
            segment.setFixedHeight(6)
            bar.addWidget(segment)
        column.addLayout(bar)
        column.addSpacing(SPACE[3])

        column.addWidget(label(title, role="title"))
        hint = label(subtitle, role="subtitle")
        hint.setWordWrap(True)
        column.addWidget(hint)
        column.addSpacing(SPACE[2])

        form = QFormLayout()
        form.setSpacing(SPACE[3])
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        column.addLayout(form)
        column.addStretch()

        error = label("", role="caption")
        error.setWordWrap(True)
        error.setStyleSheet(f"color:{DANGER};")
        error.setVisible(False)
        column.addWidget(error)
        self._errors = getattr(self, "_errors", {})
        self._errors[step] = error

        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE[3])
        column.addLayout(buttons)
        return page, form, buttons

    def _build_business(self) -> QWidget:
        page, form, buttons = self._step_page(
            1, "Datos del negocio", "El nombre aparece en la barra lateral, en los respaldos y en los tickets."
        )
        self.inp_business = FormInput("Ej: Abarrotes La Esperanza")
        self.inp_business.setMaxLength(120)
        self.inp_user = UpperLineEdit("Ej: ROSA")
        self.inp_user.setMaxLength(120)
        self.inp_user.setToolTip("Nombre con el que se ingresa todos los días.")
        self.inp_full_name = FormInput("Opcional: Rosa Martínez")
        self.inp_full_name.setMaxLength(200)
        form.addRow("Nombre del negocio *:", self.inp_business)
        form.addRow("Nombre de usuario *:", self.inp_user)
        form.addRow("Nombre completo:", self.inp_full_name)

        self._nav_buttons(buttons, back=PAGE_WELCOME, next_text="Siguiente", on_next=self._next_business)
        self.btn_business_back = self._last_back
        for widget in (self.inp_business, self.inp_user, self.inp_full_name):
            widget.returnPressed.connect(self._next_business)
        return page

    def _build_account(self) -> QWidget:
        page, form, buttons = self._step_page(
            2,
            "Cuenta del dueño",
            "El correo y la contraseña permiten recuperar el PIN si se olvida. "
            "No deben compartirse con nadie.",
        )
        self.inp_email = FormInput("tucorreo@ejemplo.com")
        self.inp_email.setMaxLength(254)
        self.inp_password = FormInput("Al menos 8, con letras y números")
        self.inp_password.setEchoMode(QLineEdit.Password)
        self.inp_password2 = FormInput("Escríbela otra vez")
        self.inp_password.setMaxLength(256)
        self.inp_password2.setMaxLength(256)
        self.inp_password2.setEchoMode(QLineEdit.Password)
        form.addRow("Correo *:", self.inp_email)
        form.addRow("Contraseña *:", self.inp_password)
        form.addRow("Confirmar contraseña *:", self.inp_password2)

        self.lbl_password_rules = label("", role="caption")
        self.lbl_password_rules.setTextFormat(Qt.RichText)
        form.addRow("", self.lbl_password_rules)
        self.inp_password.textChanged.connect(self._update_password_rules)
        self._update_password_rules()

        self._nav_buttons(buttons, back=PAGE_BUSINESS, next_text="Siguiente", on_next=self._next_account)
        for widget in (self.inp_email, self.inp_password, self.inp_password2):
            widget.returnPressed.connect(self._next_account)
        return page

    def _build_pin(self) -> QWidget:
        page, form, buttons = self._step_page(
            3,
            "PIN de acceso",
            "Cuatro dígitos para ingresar a la caja todos los días. Evite combinaciones obvias como 1234 o 0000.",
        )
        self.inp_pin = PinInput()
        self.inp_pin2 = PinInput()
        self.inp_pin.completed.connect(lambda _p: self.inp_pin2.setFocus())
        self.inp_pin2.completed.connect(lambda _p: self._finish_new())
        form.addRow("PIN *:", self.inp_pin)
        form.addRow("Confirmar PIN *:", self.inp_pin2)

        self._nav_buttons(buttons, back=PAGE_ACCOUNT, next_text="Crear mi negocio", on_next=self._finish_new)
        return page

    def _build_restore(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE[3])

        column.addWidget(label("Traer un respaldo", role="title"))
        intro = label(
            "Seleccione el archivo .zyrabak guardado en la otra computadora (normalmente en una "
            "USB). Después se ingresa con el usuario y el PIN de siempre.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        column.addWidget(intro)
        column.addSpacing(SPACE[2])

        pick = SecondaryButton("Elegir archivo…", "importar")
        pick.clicked.connect(self._pick_backup)
        column.addWidget(pick, 0, Qt.AlignLeft)

        self.backup_card = Card(elevated=False)
        card_layout = QHBoxLayout(self.backup_card)
        card_layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        card_layout.setSpacing(SPACE[3])
        self.backup_badge_holder = QHBoxLayout()
        card_layout.addLayout(self.backup_badge_holder)
        text = QVBoxLayout()
        self.lbl_backup_file = label("")
        self.lbl_backup_file.setStyleSheet(f" color:{INK};")
        self.lbl_backup_detail = label("", role="caption")
        self.lbl_backup_detail.setWordWrap(True)
        text.addWidget(self.lbl_backup_file)
        text.addWidget(self.lbl_backup_detail)
        card_layout.addLayout(text, 1)
        self.backup_card.setVisible(False)
        column.addWidget(self.backup_card)
        column.addStretch()

        buttons = QHBoxLayout()
        back = SecondaryButton("Atrás")
        back.clicked.connect(lambda: self._go(PAGE_WELCOME))
        self.btn_restore = PrimaryButton("Restaurar", "respaldo")
        self.btn_restore.setEnabled(False)
        self.btn_restore.clicked.connect(self._restore)
        buttons.addWidget(back)
        buttons.addStretch()
        buttons.addWidget(self.btn_restore)
        column.addLayout(buttons)
        return page

    def _build_import(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SPACE[3])
        column.addWidget(label("Importar desde Eleventa", role="title"))
        self.import_panel = ImportEleventaPanel()
        self.import_panel.result_ready.connect(self._on_import_result)
        self.import_panel.busy_changed.connect(lambda busy: self.btn_import_back.setEnabled(not busy))
        column.addWidget(self.import_panel, 1)
        self.lbl_import_error = label("", role="caption")
        self.lbl_import_error.setWordWrap(True)
        self.lbl_import_error.setStyleSheet(f"color:{DANGER};")
        self.lbl_import_error.setVisible(False)
        column.addWidget(self.lbl_import_error)

        buttons = QHBoxLayout()
        self.btn_import_back = SecondaryButton("Atrás")
        self.btn_import_back.clicked.connect(lambda: self._go(PAGE_WELCOME))
        self.btn_import_continue = PrimaryButton("Continuar", "flecha_derecha")
        self.btn_import_continue.setEnabled(False)
        self.btn_import_continue.clicked.connect(self._continue_after_import)
        buttons.addWidget(self.btn_import_back)
        buttons.addStretch()
        buttons.addWidget(self.btn_import_continue)
        column.addLayout(buttons)
        return page

    def _on_import_result(self, result) -> None:
        # Con diferencias en la conciliación no se avanza: primero se revisa el reporte.
        self.btn_import_continue.setEnabled(result is not None and result.ok)
        self.lbl_import_error.setVisible(False)

    def _continue_after_import(self) -> None:
        result = self.import_panel.result
        if result is None or not result.ok:
            return
        self.btn_import_continue.setEnabled(False)
        try:
            import_service.adopt(result.path)
        except ImportError_ as exc:
            self.lbl_import_error.setText(str(exc))
            self.lbl_import_error.setVisible(True)
            self.btn_import_continue.setEnabled(True)
            return
        # Los datos ya son los de Eleventa; falta crear la cuenta del dueño (la base importada no trae usuarios).
        self.imported = True
        self.btn_business_back.setVisible(False)  # ya no se puede volver a elegir cómo empezar: los datos ya están cargados
        self._go(PAGE_BUSINESS)

    def _nav_buttons(self, row: QHBoxLayout, back: int, next_text: str, on_next) -> None:
        previous = SecondaryButton("Atrás")
        previous.clicked.connect(lambda: self._go(back))
        forward = PrimaryButton(next_text, "flecha_derecha")
        forward.setAutoDefault(False)
        previous.setAutoDefault(False)
        self._last_back = previous
        if on_next == self._finish_new:
            self.btn_create = forward
        forward.clicked.connect(on_next)
        row.addWidget(previous)
        row.addStretch()
        row.addWidget(forward)

    # ── Navegación ───────────────────────────────────────────────────────

    def _go(self, page: int) -> None:
        self.pages.setCurrentIndex(page)
        focus = {
            PAGE_WELCOME: self.choice_new,
            PAGE_BUSINESS: self.inp_business,
            PAGE_ACCOUNT: self.inp_email,
            PAGE_PIN: self.inp_pin,
        }.get(page)
        if focus is not None:
            focus.setFocus()

    def _show_error(self, step: int, message: str, field: QWidget | None = None) -> None:
        error = self._errors[step]
        error.setTextFormat(Qt.PlainText)
        error.setText(message)
        error.setAccessibleName(message)
        error.setVisible(bool(message))
        if field is not None:
            field.setAccessibleDescription(message)
            field.setFocus()
            if isinstance(field, QLineEdit):
                field.selectAll()

    # ── Pasos ────────────────────────────────────────────────────────────

    def _next_business(self) -> None:
        if not self.inp_business.text().strip():
            self._show_error(1, "Escriba el nombre de su negocio.", self.inp_business)
            return
        if not self.inp_user.text().strip():
            self._show_error(1, "Escriba el nombre de usuario con el que ingresará.", self.inp_user)
            return
        self._show_error(1, "")
        self._go(PAGE_ACCOUNT)

    def _update_password_rules(self) -> None:
        password = self.inp_password.text()
        rules = [
            (len(password) >= 8, "8 caracteres o más"),
            (any(c.isalpha() for c in password), "letras"),
            (any(c.isdigit() for c in password), "números"),
        ]
        # Cada regla se pone verde en cuanto se cumple: se ve qué falta sin
        # tener que intentar y leer un error.
        partes = [
            f'<span style="color:{SUCCESS if ok else NEUTRAL_500}; font-weight:{600 if ok else 400};">{texto}</span>'
            for ok, texto in rules
        ]
        self.lbl_password_rules.setText("Debe tener: " + " · ".join(partes))

    def _next_account(self) -> None:
        email = self.inp_email.text().strip()
        password = self.inp_password.text()
        if not is_valid_email(email):
            self._show_error(2, "Ese correo no parece válido. Revise que tenga @ y un dominio.", self.inp_email)
            return
        try:
            setup_service.validate_password(password, email=email, name=self.inp_user.text())
        except AuthError as exc:
            self._show_error(2, str(exc), self.inp_password)
            return
        if password != self.inp_password2.text():
            self._show_error(2, "Las contraseñas no coinciden.", self.inp_password2)
            return
        self._show_error(2, "")
        self._go(PAGE_PIN)

    def _finish_new(self) -> None:
        if self._creating or self.result() == QDialog.DialogCode.Accepted:
            return
        pin = self.inp_pin.text()
        if pin != self.inp_pin2.text():
            self.inp_pin2.clear()
            self._show_error(3, "Los PIN no coinciden. Escríbalo de nuevo.", self.inp_pin2)
            return
        self._creating = True
        self.btn_create.setEnabled(False)
        try:
            self.session = setup_service.create_owner(
                business_name=self.inp_business.text(),
                name=self.inp_user.text(),
                email=self.inp_email.text(),
                password=self.inp_password.text(),
                pin=pin,
                full_name=self.inp_full_name.text(),
            )
        except AuthError as exc:
            # Conserva los datos de la cuenta; vuelve a pedir el PIN.
            self.inp_pin.clear()
            self.inp_pin2.clear()
            self._show_error(3, str(exc), self.inp_pin)
            return
        except Exception as exc:
            logger.error("Error en el alta inicial: {}", type(exc).__name__)
            self._show_error(3, "No se pudo guardar el negocio. Revise el espacio y los permisos de la carpeta de datos.", self.inp_pin)
            return
        finally:
            self._creating = False
            self.btn_create.setEnabled(True)
        self.accept()

    def done(self, result: int) -> None:
        for widget in (self.inp_password, self.inp_password2, self.inp_pin, self.inp_pin2):
            widget.clear()
        super().done(result)

    # ── Respaldo ─────────────────────────────────────────────────────────

    def _pick_backup(self) -> None:
        origen, _ = QFileDialog.getOpenFileName(self, "Elegir respaldo", "", "Respaldo de Zyra (*.zyrabak)")
        if origen:
            self.load_backup(Path(origen))

    def load_backup(self, path: Path) -> None:
        """Revisa el archivo y enseña qué trae antes de restaurar nada."""
        valido, detalle = backup_service.verify(path)
        self._backup_path = path if valido else None
        while self.backup_badge_holder.count():
            item = self.backup_badge_holder.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.backup_badge_holder.addWidget(
            IconBadge("ok" if valido else "error", "success" if valido else "danger", 44), 0, Qt.AlignTop
        )
        self.lbl_backup_file.setText(path.name)
        self.lbl_backup_detail.setText(detalle)
        self.lbl_backup_detail.setStyleSheet("" if valido else f"color:{DANGER};")
        self.backup_card.setVisible(True)
        self.btn_restore.setEnabled(valido)

    def _restore(self) -> None:
        if self._backup_path is None:
            return
        self.btn_restore.setEnabled(False)
        self.btn_restore.setText("Restaurando…")
        try:
            manifest = backup_service.restore_backup(self._backup_path)
        except (BackupError, AuthError) as exc:
            self.lbl_backup_detail.setText(str(exc))
            self.lbl_backup_detail.setStyleSheet(f"color:{DANGER};")
            self.btn_restore.setText("Restaurar")
            self.btn_restore.setEnabled(True)
            return
        logger.info(f"Primer arranque desde respaldo: {manifest.business_name}")
        self.restored = True
        self.accept()
