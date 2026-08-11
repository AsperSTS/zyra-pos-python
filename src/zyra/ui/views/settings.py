"""Configuración: negocio, caja, respaldos y usuarios."""

from __future__ import annotations

from pathlib import Path

from loguru import logger
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.settings import get_settings
from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.services import auth_service, backup_service
from zyra.services.backup_service import BackupError
from zyra.ui.helpers import cell, confirm, error, inform, label, warn
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Card,
    FormInput,
    PrimaryButton,
    SecondaryButton,
    StyledTable,
    TableWithEmptyState,
)


class SettingsView(BaseView):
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
        form.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        form.setSpacing(SPACE[3])

        self.chk_require_register = QCheckBox(
            "Exigir caja abierta para poder cobrar"
        )
        self.chk_blind_count = QCheckBox(
            "Conteo a ciegas: pedir el conteo antes de mostrar lo esperado"
        )
        self.spn_timeout = QSpinBox()
        self.spn_timeout.setRange(0, 480)
        self.spn_timeout.setSuffix(" min")
        self.spn_timeout.setSpecialValueText("Nunca")
        self.spn_checkpoint = QSpinBox()
        self.spn_checkpoint.setRange(1, 60)
        self.spn_checkpoint.setSuffix(" min")
        self.spn_low_stock = QSpinBox()
        self.spn_low_stock.setRange(0, 999)

        form.addRow(self.chk_require_register)
        form.addRow(self.chk_blind_count)
        form.addRow("Cerrar sesión tras:", self.spn_timeout)
        form.addRow("Guardar en disco cada:", self.spn_checkpoint)
        form.addRow("Stock bajo por defecto:", self.spn_low_stock)
        layout.addWidget(card)

        for texto in (
            "El conteo a ciegas evita que el cajero cuadre el conteo con la "
            "pantalla en vez de con el cajón. Apágalo sólo si tú haces el corte.",
            "«Cerrar sesión tras» está en Nunca a propósito: re-teclear el PIN "
            "todo el día es tedioso y el control real es el corte de caja.",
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
        card_layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[5], SPACE[5])
        card_layout.setSpacing(SPACE[3])

        self.lbl_db = label("", role="caption")
        self.lbl_db.setWordWrap(True)
        card_layout.addWidget(self.lbl_db)

        options = QFormLayout()
        self.chk_auto_backup = QCheckBox("Respaldar solo al cerrar la app")
        self.spn_keep = QSpinBox()
        self.spn_keep.setRange(1, 60)
        options.addRow(self.chk_auto_backup)
        options.addRow("Respaldos a conservar:", self.spn_keep)
        card_layout.addLayout(options)

        actions = QHBoxLayout()
        btn_now = PrimaryButton("Respaldar ahora", "💾")
        btn_now.clicked.connect(self.backup_now)
        btn_usb = SecondaryButton("Guardar en USB...", "📤")
        btn_usb.clicked.connect(self.backup_to_file)
        btn_restore = SecondaryButton("Restaurar...", "📥")
        btn_restore.clicked.connect(self.restore_from_file)
        btn_optimize = SecondaryButton("Optimizar base", "🧹")
        btn_optimize.clicked.connect(self.optimize)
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

        self.tbl_backups = TableWithEmptyState(
            ["ARCHIVO", "FECHA", "CONTENIDO", "TAMAÑO"],
            empty_icon="💾",
            empty_title="Todavía no hay respaldos",
            empty_hint="Crea el primero con «Respaldar ahora».",
            stretch_column=2,
            numeric_columns=(3,),
        )
        layout.addWidget(self.tbl_backups, 1)
        layout.addWidget(self._save_row())
        return widget

    # ── Usuarios ─────────────────────────────────────────────────────────

    def _build_users_tab(self) -> QWidget:
        widget, layout = _scroll_tab()

        self.tbl_users = StyledTable(
            ["USUARIO", "ROL", "ÚLTIMO ACCESO", "ESTADO"], stretch_column=0
        )
        layout.addWidget(self.tbl_users, 1)

        nota = label(
            "El alta y el cambio de PIN todavía se hacen desde código "
            "(`auth_service`). La pantalla para gestionarlos está pendiente.",
            role="caption",
        )
        nota.setWordWrap(True)
        layout.addWidget(nota)
        return widget

    # ── Guardar ──────────────────────────────────────────────────────────

    def _save_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch()
        btn = PrimaryButton("Guardar cambios", "💾")
        btn.clicked.connect(self.save)
        layout.addWidget(btn)
        return row

    def save(self) -> None:
        settings = get_settings()
        settings.business_name = self.inp_business.text().strip() or "Mi Negocio"
        settings.currency_symbol = self.inp_currency.text().strip() or "$"
        settings.receipt_footer = self.inp_footer.text().strip()
        settings.require_open_register = self.chk_require_register.isChecked()
        settings.blind_cash_count = self.chk_blind_count.isChecked()
        settings.session_timeout_minutes = self.spn_timeout.value()
        settings.checkpoint_minutes = self.spn_checkpoint.value()
        settings.low_stock_default = self.spn_low_stock.value()
        settings.auto_backup = self.chk_auto_backup.isChecked()
        settings.auto_backup_keep = self.spn_keep.value()
        settings.save()

        logger.info("Configuración guardada.")
        inform(
            self,
            "Guardado",
            "La configuración se guardó.\n\n"
            "Algunos cambios (nombre del negocio, tiempo de sesión) se aplican "
            "al volver a entrar.",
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
            "Se hará un respaldo de lo que tienes ahora antes de continuar.\n\n"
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
            "Cierra y vuelve a abrir Zyra para que todo cargue de nuevo.",
        )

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
        self.spn_timeout.setValue(settings.session_timeout_minutes)
        self.spn_checkpoint.setValue(settings.checkpoint_minutes)
        self.spn_low_stock.setValue(settings.low_stock_default)
        self.chk_auto_backup.setChecked(settings.auto_backup)
        self.spn_keep.setValue(settings.auto_backup_keep)

        self._render_database()
        self._render_backups()
        self._render_users()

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
        usuarios = auth_service.list_users(include_inactive=True)
        self.tbl_users.setRowCount(len(usuarios))
        for row, usuario in enumerate(usuarios):
            self.tbl_users.setItem(row, 0, cell(usuario.name, bold=True))
            self.tbl_users.setItem(row, 1, cell(usuario.role_label))
            self.tbl_users.setItem(
                row,
                2,
                cell(
                    f"{usuario.last_login:%d/%m/%Y %H:%M}"
                    if usuario.last_login
                    else "nunca"
                ),
            )
            self.tbl_users.setItem(
                row,
                3,
                cell(
                    "Activo" if usuario.active else "Inactivo",
                    color=SUCCESS if usuario.active else DANGER,
                ),
            )


def _scroll_tab() -> tuple[QWidget, QVBoxLayout]:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, SPACE[4], 0, 0)
    layout.setSpacing(SPACE[3])
    return widget, layout
