"""Configuración: negocio, caja, respaldos y usuarios."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from loguru import logger
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QLabel,
)

from zyra.config.settings import PRESET_OPTIONS, get_settings, reload_settings
from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.core.formatting import fmt_relative
from zyra.services import auth_service, backup_service, branding_service
from zyra.services.backup_service import BackupError
from zyra.ui.helpers import bold_font, cell, centered, confirm, error, inform, label, warn
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Badge,
    Card,
    FormInput,
    IconButton,
    PrimaryButton,
    SecondaryButton,
    StyledCombo,
    StyledTable,
    TableWithEmptyState,
)


class SettingsView(BaseView):
    #: El logo o el nombre del negocio cambiaron: la barra lateral se vuelve a dibujar.
    branding_changed = Signal()
    title = "Configuración"
    subtitle = "Negocio, caja, respaldos y usuarios"
    required_permission = "configuracion"

    def __init__(self, parent=None):
        super().__init__(parent)

        layout = self.build_root()
        self.build_header(layout)

        tabs = QTabWidget()
        tabs.addTab(self._build_business_tab(), "Negocio")
        tabs.addTab(self._build_register_tab(), "Caja")
        tabs.addTab(self._build_backup_tab(), "Respaldos")
        tabs.addTab(self._build_users_tab(), "Usuarios")
        layout.addWidget(tabs, 1)
        self.tabs = tabs

    # ── Negocio ──────────────────────────────────────────────────────────

    def _build_logo_row(self) -> QWidget:
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(SPACE[3])
        self.lbl_logo = QLabel()
        self.lbl_logo.setFixedSize(72, 72)
        self.lbl_logo.setAlignment(Qt.AlignCenter)
        self.lbl_logo.setStyleSheet("border:1px dashed #A2A6B0; border-radius:10px; color:#676B78;")
        self.btn_logo = SecondaryButton("Cargar logo…", "importar")
        self.btn_logo.clicked.connect(self.choose_logo)
        self.btn_logo_remove = SecondaryButton("Quitar")
        self.btn_logo_remove.clicked.connect(self.remove_logo)
        hint = label("Aparece en la barra lateral y en los reportes. Se recomienda una imagen cuadrada.", role="caption")
        hint.setWordWrap(True)
        column = QVBoxLayout()
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_logo)
        buttons.addWidget(self.btn_logo_remove)
        buttons.addStretch()
        column.addLayout(buttons)
        column.addWidget(hint)
        box.addWidget(self.lbl_logo)
        box.addLayout(column, 1)
        self._show_logo()
        return row

    def _show_logo(self) -> None:
        image = branding_service.load_logo()
        if image is None:
            self.lbl_logo.setPixmap(QPixmap())
            self.lbl_logo.setText("Sin logo")
        else:
            self.lbl_logo.setText("")
            self.lbl_logo.setPixmap(QPixmap.fromImage(image).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.btn_logo_remove.setEnabled(image is not None)

    def choose_logo(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(self, "Elegir el logo del negocio", "", "Imágenes (*.png *.jpg *.jpeg *.bmp *.gif *.webp)")
        if path:
            self.apply_logo(Path(path))

    def apply_logo(self, path: Path) -> bool:
        try:
            branding_service.set_logo(path)
        except branding_service.BrandingError as exc:
            warn(self, "No se pudo usar la imagen", str(exc))
            return False
        self._show_logo()
        self.branding_changed.emit()
        return True

    def remove_logo(self) -> None:
        branding_service.remove_logo()
        self._show_logo()
        self.branding_changed.emit()

    def _build_business_tab(self) -> QWidget:
        widget, layout = _scroll_tab()

        card = Card()
        form = QFormLayout(card)
        form.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        form.setSpacing(SPACE[3])

        self.inp_business = FormInput("Nombre del negocio")
        self.inp_currency = FormInput("$")
        self.inp_currency.setMaximumWidth(80)
        self.inp_footer = FormInput("Mensaje al final del ticket")

        form.addRow("Nombre del negocio:", self.inp_business)
        form.addRow("Logo del negocio (opcional):", self._build_logo_row())
        form.addRow("Símbolo de moneda:", self.inp_currency)
        form.addRow("Pie del ticket:", self.inp_footer)
        layout.addWidget(card)

        layout.addWidget(
            label(
                "El nombre aparece en la barra lateral, en el título de la "
                "ventana y en los respaldos.",
                role="caption",
            )
        )
        layout.addWidget(self._save_row())
        layout.addStretch()
        return widget

    # ── Caja ─────────────────────────────────────────────────────────────

    def _build_register_tab(self) -> QWidget:
        widget, layout = _scroll_tab()

        card = Card()
        form = QFormLayout(card)
        form.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        form.setSpacing(SPACE[2])

        self.chk_require_register = QCheckBox(
            "Exigir caja abierta para poder cobrar"
        )
        self.chk_blind_count = QCheckBox(
            "Conteo a ciegas: pedir el conteo antes de mostrar lo esperado"
        )
        self.cmb_timeout = _preset("session_timeout_minutes")
        self.cmb_checkpoint = _preset("checkpoint_minutes")
        self.cmb_low_stock = _preset("low_stock_default")
        self.cmb_refresh = _preset("dashboard_refresh_seconds")

        form.addRow(self.chk_require_register)
        form.addRow(self.chk_blind_count)
        form.addRow("Inactividad antes de cerrar sesión:", self.cmb_timeout)
        form.addRow("Mantenimiento de la base:", self.cmb_checkpoint)
        form.addRow("Stock bajo por defecto:", self.cmb_low_stock)
        form.addRow("Actualizar dashboard cada:", self.cmb_refresh)
        layout.addWidget(card)

        for texto in (
            "El conteo a ciegas evita que el cajero cuadre el conteo con la "
            "pantalla en vez de con el cajón. Apáguelo sólo si el dueño hace el corte personalmente.",
            "«Nunca» mantiene la sesión abierta hasta cerrarla manualmente. "
            "Los demás tiempos cuentan desde la última actividad.",
            "Cada operación se guarda al confirmarla. El mantenimiento reúne "
            "el archivo de registro; no retrasa el guardado de ventas.",
        ):
            hint = label(texto, role="caption")
            hint.setWordWrap(True)
            layout.addWidget(hint)

        layout.addWidget(self._save_row())
        layout.addStretch()
        return widget

    # ── Respaldos ────────────────────────────────────────────────────────

    def _build_backup_tab(self) -> QWidget:
        widget, layout = _scroll_tab()

        card = Card()
        card_layout = QVBoxLayout(card)
        # Con 20/12 px esta tarjeta pedía 216 px y la pestaña sólo le daba 192: el
        # selector y los botones se encimaban. Se ajustó a 16/8.
        card_layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        card_layout.setSpacing(SPACE[2])

        self.lbl_db = label("", role="caption")
        self.lbl_db.setWordWrap(True)
        card_layout.addWidget(self.lbl_db)

        options = QHBoxLayout()
        self.chk_auto_backup = QCheckBox("Respaldar solo al cerrar la app")
        self.cmb_keep = _preset("auto_backup_keep")
        options.addWidget(self.chk_auto_backup)
        options.addStretch()
        options.addWidget(label("Respaldos a conservar:"))
        options.addWidget(self.cmb_keep)
        card_layout.addLayout(options)

        actions = QHBoxLayout()
        btn_now = PrimaryButton("Respaldar ahora", "respaldo")
        btn_now.clicked.connect(self.backup_now)
        btn_usb = SecondaryButton("Guardar en USB…", "exportar")
        btn_usb.clicked.connect(self.backup_to_file)
        btn_restore = SecondaryButton("Restaurar…", "importar")
        btn_restore.clicked.connect(self.restore_from_file)
        btn_optimize = SecondaryButton("Optimizar base", "limpiar")
        btn_optimize.clicked.connect(self.optimize)
        self.btn_import_eleventa = SecondaryButton("Importar de Eleventa…", "importar")
        self.btn_import_eleventa.setToolTip("Solo se puede hacer una vez: después, los datos de Eleventa ya están en Zyra.")
        self.btn_import_eleventa.clicked.connect(self.import_from_eleventa)
        for button in (btn_now, btn_usb, btn_restore, btn_optimize):
            actions.addWidget(button)
        actions.addStretch()
        card_layout.addLayout(actions)
        layout.addWidget(card)

        aviso = label(
            "Un respaldo en el mismo disco no protege contra que se descomponga "
            "el disco. Copia un archivo a una USB de vez en cuando.",
            role="caption",
        )
        aviso.setWordWrap(True)
        layout.addWidget(aviso)

        # Aparte de la fila de botones de arriba: cinco botones no caben en pantallas chicas.
        migrar = QHBoxLayout()
        migrar.addWidget(self.btn_import_eleventa)
        migrar.addWidget(label("Traslada los datos de Eleventa a Zyra sin instalar software adicional.", role="caption"), 1)
        layout.addLayout(migrar)

        self.tbl_backups = TableWithEmptyState(
            ["ARCHIVO", "FECHA", "CONTENIDO", "TAMAÑO"],
            empty_icon="respaldo",
            empty_title="Todavía no hay respaldos",
            empty_hint="Cree el primero con «Respaldar ahora».",
            stretch_column=2,
            numeric_columns=(3,),
        )
        layout.addWidget(self.tbl_backups, 1)
        layout.addWidget(self._save_row())
        return widget

    # ── Usuarios ─────────────────────────────────────────────────────────

    def _build_users_tab(self) -> QWidget:
        widget, layout = _scroll_tab()

        top = QHBoxLayout()
        intro = label(
            "Cada persona entra con su nombre y PIN. Así cada venta, abono y corte "
            "queda firmado con quién lo hizo.",
            role="subtitle",
        )
        intro.setWordWrap(True)
        top.addWidget(intro, 1)
        self.btn_new_user = PrimaryButton("Nuevo usuario", "agregar")
        self.btn_new_user.clicked.connect(self._new_user)
        top.addWidget(self.btn_new_user)
        layout.addLayout(top)

        self.tbl_users = StyledTable(
            ["USUARIO", "ROL", "CORREO", "ÚLTIMO ACCESO", "ESTADO", ""], stretch_column=0
        )
        self.tbl_users.fix_column_width(4, 120)
        self.tbl_users.fix_column_width(5, 156)
        self.tbl_users.set_touch_mode(True)
        card = Card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
        card_layout.addWidget(self.tbl_users)
        layout.addWidget(card, 1)
        return widget

    def _new_user(self) -> None:
        from zyra.ui.dialogs.users import UserDialog

        if UserDialog(self).exec() == QDialog.DialogCode.Accepted:
            self._render_users()

    def _edit_user(self, user_id: int) -> None:
        from zyra.ui.dialogs.users import EditUserDialog

        if EditUserDialog(user_id, self).exec() == QDialog.DialogCode.Accepted:
            self._render_users()
            inform(self, "Datos actualizados", "Los datos quedaron guardados.")

    def _change_pin(self, user_id: int, name: str) -> None:
        from zyra.ui.dialogs.users import ChangePinDialog

        if ChangePinDialog(user_id, name, self).exec() == QDialog.DialogCode.Accepted:
            inform(self, "PIN actualizado", f"El PIN de {name.title()} quedó cambiado.")

    def _toggle_active(self, user_id: int, name: str, active: bool) -> None:
        accion = "reactivar" if not active else "desactivar"
        detalle = (
            "Ya no podrá entrar, pero sus ventas y cortes anteriores se conservan."
            if active
            else "Podrá volver a entrar con su PIN."
        )
        if not confirm(self, f"{accion.capitalize()} usuario", f"¿{accion.capitalize()} a {name.title()}?\n\n{detalle}",
                       dangerous=active):
            return
        try:
            auth_service.set_active(user_id, not active)
        except auth_service.AuthError as exc:
            warn(self, "No se pudo", str(exc))
            return
        self._render_users()

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()
        btn = PrimaryButton("Guardar cambios", "guardar")
        btn.clicked.connect(self.save)
        layout.addWidget(btn)
        return row

    def save(self) -> None:
        auth_service.require("configuracion")
        settings = replace(get_settings())
        settings.business_name = self.inp_business.text().strip() or "Mi Negocio"
        settings.currency_symbol = self.inp_currency.text().strip() or "$"
        settings.receipt_footer = self.inp_footer.text().strip()
        settings.require_open_register = self.chk_require_register.isChecked()
        settings.blind_cash_count = self.chk_blind_count.isChecked()
        settings.session_timeout_minutes = self.cmb_timeout.currentData()
        settings.checkpoint_minutes = self.cmb_checkpoint.currentData()
        settings.low_stock_default = self.cmb_low_stock.currentData()
        settings.auto_backup = self.chk_auto_backup.isChecked()
        settings.auto_backup_keep = self.cmb_keep.currentData()
        settings.dashboard_refresh_seconds = self.cmb_refresh.currentData()
        try:
            settings.save()
        except (OSError, ValueError) as exc:
            logger.exception("No se pudo guardar la configuración")
            error(self, "No se guardó", str(exc))
            return

        reload_settings()
        self.branding_changed.emit()  # el nombre del negocio se actualiza ya en la barra lateral
        logger.info("Configuración guardada.")
        inform(
            self,
            "Guardado",
            "La configuración se guardó.\n\n"
            "Los cambios de sesión y mantenimiento se aplican al volver a entrar.",
        )

    # ── Acciones de respaldo ─────────────────────────────────────────────

    def backup_now(self) -> None:
        try:
            path = backup_service.create_backup(note="Desde configuración")
        except BackupError as exc:
            warn(self, "No se pudo respaldar", str(exc))
            return
        inform(self, "Respaldo creado", f"{path.name}\n\nGuardado en:\n{path.parent}")
        self.refresh()

    def backup_to_file(self) -> None:
        destino, _ = QFileDialog.getSaveFileName(
            self, "Guardar respaldo", "zyra.zyrabak", "Respaldo de Zyra (*.zyrabak)"
        )
        if not destino:
            return
        try:
            path = backup_service.create_backup(destination=Path(destino))
        except BackupError as exc:
            warn(self, "No se pudo respaldar", str(exc))
            return
        inform(self, "Respaldo guardado", str(path))

    def restore_from_file(self) -> None:
        if not auth_service.can("restaurar_respaldo"):
            warn(
                self,
                "Sin permiso",
                "Sólo el dueño puede restaurar un respaldo: reemplaza todos los "
                "datos del negocio.",
            )
            return

        origen, _ = QFileDialog.getOpenFileName(
            self, "Elegir respaldo", "", "Respaldo de Zyra (*.zyrabak)"
        )
        if not origen:
            return

        valido, detalle = backup_service.verify(Path(origen))
        if not valido:
            warn(self, "Respaldo no válido", detalle)
            return

        if not confirm(
            self,
            "Restaurar respaldo",
            f"{detalle}\n\n"
            "Esto REEMPLAZA todos los datos actuales.\n"
            "Antes se hará un respaldo de los datos actuales.\n\n"
            "¿Continuar?",
            dangerous=True,
        ):
            return

        try:
            manifiesto = backup_service.restore_backup(Path(origen))
        except BackupError as exc:
            error(self, "No se pudo restaurar", str(exc))
            return

        inform(
            self,
            "Respaldo restaurado",
            f"{manifiesto.business_name} — {manifiesto.summary()}\n\n"
            "Cierre y vuelva a abrir Zyra para cargar los datos restaurados.",
        )

    def import_from_eleventa(self) -> None:
        if not auth_service.can("restaurar_respaldo"):
            warn(self, "Sin permiso", "Sólo el dueño puede importar datos: reemplazan todos los de Zyra.")
            return
        from zyra.ui.dialogs import ImportEleventaDialog

        ImportEleventaDialog(self).exec()

    def optimize(self) -> None:
        resultado = backup_service.optimize_database()
        inform(
            self,
            "Base optimizada",
            f"Antes:    {resultado['antes_mb']:.1f} MB\n"
            f"Después:  {resultado['despues_mb']:.1f} MB\n"
            f"Liberado: {resultado['liberado_mb']:.1f} MB",
        )
        self.refresh()

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        settings = get_settings()
        self.inp_business.setText(settings.business_name)
        self.inp_currency.setText(settings.currency_symbol)
        self.inp_footer.setText(settings.receipt_footer)
        self.chk_require_register.setChecked(settings.require_open_register)
        self.chk_blind_count.setChecked(settings.blind_cash_count)
        self.cmb_timeout.setCurrentIndex(self.cmb_timeout.findData(settings.session_timeout_minutes))
        self.cmb_checkpoint.setCurrentIndex(self.cmb_checkpoint.findData(settings.checkpoint_minutes))
        self.cmb_low_stock.setCurrentIndex(self.cmb_low_stock.findData(settings.low_stock_default))
        self.cmb_refresh.setCurrentIndex(self.cmb_refresh.findData(settings.dashboard_refresh_seconds))
        self.chk_auto_backup.setChecked(settings.auto_backup)
        self.cmb_keep.setCurrentIndex(self.cmb_keep.findData(settings.auto_backup_keep))

        self._render_database()
        self._render_backups()
        self._render_users()
        # Una vez usados los datos de Eleventa, la opción desaparece: importar otra vez borraría lo que se registró después.
        self.btn_import_eleventa.setVisible(not settings.eleventa_imported_at and auth_service.can("restaurar_respaldo"))

    def _render_database(self) -> None:
        stats = backup_service.database_stats()
        estado = "sana" if stats["sana"] else f"CON PROBLEMAS: {stats['detalle']}"
        self.lbl_db.setText(
            f"Base de datos: {stats['ruta']}\n"
            f"Tamaño: {stats['tamano_mb']:.1f} MB · Estado: {estado}"
        )
        self.lbl_db.setStyleSheet(
            f"color:{SUCCESS if stats['sana'] else DANGER}; font-size:12px;"
        )

    def _render_backups(self) -> None:
        respaldos = backup_service.list_backups()
        self.tbl_backups.set_row_count(len(respaldos))
        for row, info in enumerate(respaldos):
            self.tbl_backups.setItem(row, 0, cell(info.name))
            self.tbl_backups.setItem(
                row, 1, cell(f"{info.stored.modified:%d/%m/%Y %H:%M}")
            )
            self.tbl_backups.setItem(
                row,
                2,
                cell(
                    info.manifest.summary() if info.manifest else (info.problem or "—"),
                    color=None if info.is_valid else DANGER,
                ),
            )
            self.tbl_backups.setItem(row, 3, cell(f"{info.stored.size_mb:.1f} MB"))

    def _render_users(self) -> None:
        puede = auth_service.can("gestionar_usuarios")
        self.btn_new_user.setVisible(puede)
        usuarios = auth_service.list_users(include_inactive=True)
        self.tbl_users.setRowCount(len(usuarios))
        for row, usuario in enumerate(usuarios):
            nombre = cell(usuario.name.title(), bold=True)
            nombre.setFont(bold_font(14))  # el nombre es lo primero que se lee de la fila: no puede verse más chico que el resto
            self.tbl_users.setItem(row, 0, nombre)
            self.tbl_users.setItem(row, 1, cell(usuario.role_label))
            self.tbl_users.setItem(
                row,
                2,
                cell(
                    usuario.email or "—",
                    tooltip="Con correo y contraseña puede recuperar su PIN"
                    if usuario.email
                    else "Sin correo: el cambio de PIN lo realiza el dueño",
                ),
            )
            self.tbl_users.setItem(
                row, 3, cell(fmt_relative(usuario.last_login) if usuario.last_login else "nunca ha entrado")
            )
            self.tbl_users.setCellWidget(
                row,
                4,
                centered(Badge("Activo" if usuario.active else "Inactivo", "success" if usuario.active else "neutral"),
                         align_left=True),
            )

            botones = []
            if puede:
                editar = IconButton("editar", f"Editar los datos de {usuario.name.title()}", variant="secondary", size=32)
                editar.clicked.connect(lambda _c=False, u=usuario: self._edit_user(u.id))
                botones.append(editar)
                pin = IconButton("llave", f"Cambiar el PIN de {usuario.name.title()}", variant="secondary", size=32)
                pin.clicked.connect(lambda _c=False, u=usuario: self._change_pin(u.id, u.name))
                toggle = IconButton(
                    "candado" if usuario.active else "candado_abierto",
                    "Desactivar" if usuario.active else "Reactivar",
                    variant="danger-soft" if usuario.active else "secondary",
                    size=32,
                )
                toggle.clicked.connect(lambda _c=False, u=usuario: self._toggle_active(u.id, u.name, u.active))
                botones += [pin, toggle]
            self.tbl_users.setCellWidget(row, 5, centered(*botones, align_left=True))



def _scroll_tab() -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, SPACE[4], 0, 0)
    layout.setSpacing(SPACE[3])
    return widget, layout


def _preset(key: str) -> StyledCombo:
    combo = StyledCombo()
    combo.setEditable(False)
    for title, value in PRESET_OPTIONS[key]:
        combo.addItem(title, value)
    return combo
