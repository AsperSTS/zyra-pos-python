"""Barra lateral de navegación, colapsable."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from zyra import APP_VERSION
from zyra.config.theme import ACCENT_500, SPACE, Breakpoint
from zyra.services import auth_service
from zyra.ui.helpers import label
from zyra.ui.widgets import IconButton, NavButton


@dataclass(frozen=True)
class NavItem:
    icon: str
    label: str
    shortcut: str
    #: Permiso necesario. None = visible para cualquiera con sesión.
    permission: str | None = None


#: Orden de las secciones. `MainWindow` construye el stack a partir de esto,
#: así que agregar una sección es agregar una línea aquí (y su vista).
NAV_ITEMS = (
    NavItem("🛒", "Punto de Venta", "Ctrl+1", "vender"),
    NavItem("💵", "Caja", "Ctrl+2", "abrir_caja"),
    NavItem("📊", "Dashboard", "Ctrl+3"),
    NavItem("💡", "Insights", "Ctrl+4", "ver_insights"),
    NavItem("📦", "Inventario", "Ctrl+5"),
    NavItem("📒", "Créditos", "Ctrl+6", "cobrar_fiado"),
    NavItem("📈", "Reportes", "Ctrl+7", "ver_reportes"),
    NavItem("💸", "Gastos", "Ctrl+8", "registrar_gasto"),
    NavItem("⚙️", "Configuración", "Ctrl+9", "configuracion"),
)


class Sidebar(QFrame):
    nav_changed = Signal(int)
    logout_requested = Signal()

    def __init__(self, business_name: str = "ZYRA", parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._collapsed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_logo(business_name))
        layout.addSpacing(SPACE[3])

        self.buttons: list[NavButton] = []
        for index, item in enumerate(NAV_ITEMS):
            button = NavButton(item.icon, item.label)
            button.setToolTip(f"{item.label} ({item.shortcut})")
            button.clicked.connect(lambda _checked=False, i=index: self._on_click(i))
            self.buttons.append(button)
            layout.addWidget(button)

        layout.addStretch()
        layout.addWidget(self._build_footer())

    def _build_logo(self, business_name: str) -> QFrame:
        frame = QFrame()
        frame.setObjectName("SidebarLogo")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(SPACE[5], SPACE[5], SPACE[4], SPACE[5])
        layout.setSpacing(0)

        self.lbl_brand = label("ZYRA")
        self.lbl_brand.setStyleSheet(
            f"color:{ACCENT_500}; font-size:21px; font-weight:900; letter-spacing:4px;"
        )
        self.lbl_business = label(business_name)
        self.lbl_business.setStyleSheet(
            "color:#6b7099; font-size:10px; font-weight:600; letter-spacing:1px;"
        )
        layout.addWidget(self.lbl_brand)
        layout.addWidget(self.lbl_business)
        return frame

    def _build_footer(self) -> QFrame:
        frame = QFrame()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[4])
        layout.setSpacing(SPACE[2])

        user_row = QHBoxLayout()
        user_row.setSpacing(SPACE[2])

        self.lbl_user = label("")
        self.lbl_user.setStyleSheet(
            "color:#c4cad9; font-size:12px; font-weight:600;"
        )
        user_row.addWidget(self.lbl_user, 1)

        self.btn_logout = IconButton("⏻", "Cerrar sesión")
        self.btn_logout.setStyleSheet("color:#8a90a8;")
        self.btn_logout.clicked.connect(self.logout_requested.emit)
        user_row.addWidget(self.btn_logout)
        layout.addLayout(user_row)

        self.lbl_version = label(f"v{APP_VERSION}")
        self.lbl_version.setAlignment(Qt.AlignLeft)
        self.lbl_version.setStyleSheet("color:#3f4463; font-size:10px;")
        layout.addWidget(self.lbl_version)
        return frame

    # ── Estado ───────────────────────────────────────────────────────────

    def refresh_user(self) -> None:
        session = auth_service.current()
        if session is None:
            self.lbl_user.setText("")
            return
        self.lbl_user.setText(
            session.name if self._collapsed else f"{session.name}\n{session.role_label}"
        )
        self.lbl_user.setToolTip(f"{session.name} — {session.role_label}")

    def apply_permissions(self) -> None:
        """Esconde lo que el rol no puede usar.

        Es sólo cosmético: el control real está en los servicios. Un botón
        escondido no protege nada, pero enseñarle a un cajero seis secciones
        que le van a rebotar tampoco ayuda.
        """
        for index, item in enumerate(NAV_ITEMS):
            allowed = item.permission is None or auth_service.can(item.permission)
            self.buttons[index].setVisible(allowed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        for button in self.buttons:
            button.set_collapsed(collapsed)
        self.lbl_brand.setText("Z" if collapsed else "ZYRA")
        self.lbl_business.setVisible(not collapsed)
        self.lbl_version.setVisible(not collapsed)
        self.refresh_user()

    def apply_breakpoint(self, breakpoint: Breakpoint) -> None:
        self.setFixedWidth(breakpoint.sidebar_width)
        self.set_collapsed(breakpoint.sidebar_collapsed)

    def _on_click(self, index: int) -> None:
        self.set_active(index)
        self.nav_changed.emit(index)

    def set_active(self, index: int) -> None:
        for position, button in enumerate(self.buttons):
            button.setChecked(position == index)
