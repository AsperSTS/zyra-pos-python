"""Barra lateral de navegación, colapsable.

Carbón con la sección activa en lima, como la referencia de diseño. Las
secciones se agrupan en tres bloques (**Operación**, **Negocio**, **Ajustes**)
porque nueve opciones seguidas rebasan lo que se abarca de un vistazo (Miller:
~7 elementos); agrupadas, se leen como tres grupos cortos.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from zyra import APP_VERSION
from zyra.config.theme import INK, INK_700, LIME, SPACE, Breakpoint
from zyra.services import auth_service
from zyra.ui.widgets import ElidedLabel, IconButton, NavButton


@dataclass(frozen=True)
class NavItem:
    icon: str
    label: str
    shortcut: str
    #: Permiso necesario. None = visible para cualquiera con sesión.
    permission: str | None = None
    #: Encabezado del bloque al que pertenece.
    group: str = ""


#: Orden de las secciones. `MainWindow` construye el stack a partir de esto,
#: así que agregar una sección es agregar una línea aquí (y su vista).
NAV_ITEMS = (
    NavItem("venta", "Punto de Venta", "Ctrl+1", "vender", "Operación"),
    NavItem("caja", "Caja", "Ctrl+2", "abrir_caja", "Operación"),
    NavItem("dashboard", "Dashboard", "Ctrl+3", None, "Negocio"),
    NavItem("insights", "Análisis", "Ctrl+4", "ver_insights", "Negocio"),
    NavItem("inventario", "Inventario", "Ctrl+5", None, "Negocio"),
    NavItem("creditos", "Créditos", "Ctrl+6", "cobrar_fiado", "Negocio"),
    NavItem("reportes", "Reportes", "Ctrl+7", "ver_reportes", "Negocio"),
    NavItem("gastos", "Gastos", "Ctrl+8", "registrar_gasto", "Negocio"),
    NavItem("configuracion", "Configuración", "Ctrl+9", "configuracion", "Ajustes"),
)


class Sidebar(QFrame):
    nav_changed = Signal(int)
    logout_requested = Signal()

    def __init__(self, business_name: str = "Mi Negocio", parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self._collapsed = False
        self._group_labels: list[QLabel] = []
        self._compact = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[3], SPACE[5], SPACE[3], SPACE[4])
        layout.setSpacing(2)
        self._column = layout

        layout.addWidget(self._build_brand(business_name))
        layout.addSpacing(SPACE[4])

        self.buttons: list[NavButton] = []
        current_group = None
        for index, item in enumerate(NAV_ITEMS):
            if item.group != current_group:
                current_group = item.group
                heading = QLabel(item.group.upper())
                heading.setStyleSheet(_group_style(compact=False))
                self._group_labels.append(heading)
                layout.addWidget(heading)

            button = NavButton(item.icon, item.label)
            button.setToolTip(f"{item.label}  ({item.shortcut})")
            button.clicked.connect(lambda _checked=False, i=index: self._on_click(i))
            self.buttons.append(button)
            layout.addWidget(button)

        layout.addStretch()
        layout.addWidget(self._build_footer())

    # ── Altura ───────────────────────────────────────────────────────────

    def set_compact(self, compact: bool) -> None:
        """Versión baja para ventanas de poco alto.

        Botones de 36 px en vez de 44, encabezados más juntos, márgenes menores y
        sin el número de versión. Sin esto la barra pedía ~648 px de alto y la
        ventana no cabía en una laptop de 1366×768 con Windows al 125 %.
        """
        if compact == self._compact:
            return
        self._compact = compact
        _repolish(self, "compact", compact)
        for button in self.buttons:
            _repolish(button, "compact", compact)
        for heading in self._group_labels:
            heading.setStyleSheet(_group_style(compact))
        margins = (SPACE[3], SPACE[3], SPACE[3], SPACE[3]) if compact else (SPACE[3], SPACE[5], SPACE[3], SPACE[4])
        self._column.setContentsMargins(*margins)
        self.lbl_version.setVisible(not compact)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_brand(self, business_name: str) -> QFrame:
        frame = QFrame()
        row = QHBoxLayout(frame)
        row.setContentsMargins(SPACE[2], 0, 0, 0)
        row.setSpacing(SPACE[3])

        self.lbl_mark = QLabel("Z")
        self.lbl_mark.setAlignment(Qt.AlignCenter)
        self.lbl_mark.setFixedSize(36, 36)
        row.addWidget(self.lbl_mark)

        column = QVBoxLayout()
        column.setSpacing(0)
        self.lbl_brand = QLabel("Zyra")
        self.lbl_brand.setStyleSheet("color:#FFFFFF; font-size:18px; font-weight:600;")
        self.lbl_business = ElidedLabel(business_name)
        self.lbl_business.setStyleSheet("color:#9DA1AB; font-size:12px;")
        column.addWidget(self.lbl_brand)
        column.addWidget(self.lbl_business)
        row.addLayout(column, 1)
        self.refresh_brand()
        return frame

    def refresh_brand(self) -> None:
        """Muestra el logo del negocio si lo hay; si no, la marca de Zyra. También actualiza el nombre."""
        from zyra.config.settings import get_settings
        from zyra.services import branding_service

        self.lbl_business.setText(get_settings().business_name)
        image = branding_service.load_logo()
        if image is None:
            self.lbl_mark.setPixmap(QPixmap())
            self.lbl_mark.setText("Z")
            self.lbl_mark.setStyleSheet(
                f"background:{LIME}; color:{INK}; border-radius:12px; font-size:19px; font-weight:600;"
            )
            self.lbl_mark.setToolTip("")
            return
        pixmap = QPixmap.fromImage(image).scaled(36, 36, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.lbl_mark.setText("")
        self.lbl_mark.setPixmap(pixmap)
        self.lbl_mark.setStyleSheet("background:transparent;")
        self.lbl_mark.setToolTip(get_settings().business_name)

    def _build_footer(self) -> QFrame:
        frame = QFrame()
        frame.setStyleSheet(f"QFrame {{ background:{INK_700}; border-radius:14px; }}")
        row = QHBoxLayout(frame)
        row.setContentsMargins(SPACE[2], SPACE[2], SPACE[1], SPACE[2])
        row.setSpacing(SPACE[2])

        self.lbl_avatar = QLabel("")
        self.lbl_avatar.setAlignment(Qt.AlignCenter)
        self.lbl_avatar.setFixedSize(34, 34)
        self.lbl_avatar.setStyleSheet(
            f"background:{LIME}; color:{INK}; border-radius:17px;"
            " font-size:13px; font-weight:600;"
        )
        row.addWidget(self.lbl_avatar)

        column = QVBoxLayout()
        column.setSpacing(0)
        self.lbl_user = ElidedLabel("")
        self.lbl_user.setStyleSheet("color:#FFFFFF; font-size:13px; background:transparent;")
        self.lbl_role = QLabel("")
        self.lbl_role.setStyleSheet("color:#9DA1AB; font-size:12px; background:transparent;")
        column.addWidget(self.lbl_user)
        column.addWidget(self.lbl_role)
        self._user_column = column
        row.addLayout(column, 1)

        self.btn_logout = IconButton("salir", "Cerrar sesión", variant="ghost", size=34)
        from zyra.ui.icons import icon

        self.btn_logout.setIcon(icon("salir", "#C9CCD3"))
        self.btn_logout.setStyleSheet("QPushButton{background:transparent;} QPushButton:hover{background:#3A3E46;}")
        self.btn_logout.clicked.connect(self.logout_requested.emit)
        row.addWidget(self.btn_logout)

        self.lbl_version = QLabel(f"v{APP_VERSION}")
        self.lbl_version.setStyleSheet("color:#6B707A; font-size:11px; background:transparent;")
        self.lbl_version.setAlignment(Qt.AlignRight)

        wrapper = QFrame()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(SPACE[2])
        wrapper_layout.addWidget(frame)
        wrapper_layout.addWidget(self.lbl_version)
        self._user_frame = frame
        return wrapper

    # ── Estado ───────────────────────────────────────────────────────────

    def refresh_user(self) -> None:
        session = auth_service.current()
        if session is None:
            self.lbl_user.setText("")
            self.lbl_role.setText("")
            self.lbl_avatar.setText("")
            return
        self.lbl_avatar.setText(_initials(session.name))
        self.lbl_user.setText(session.name.title())
        self.lbl_role.setText(session.role_label)
        self._user_frame.setToolTip(f"{session.name} — {session.role_label}")

    def apply_permissions(self) -> None:
        """Esconde lo que el rol no puede usar.

        Es sólo cosmético: el control real está en los servicios. Un botón
        escondido no protege nada, pero enseñarle a un cajero secciones que le
        van a rebotar tampoco ayuda. Un encabezado de grupo sin secciones
        visibles también se esconde.
        """
        visible_groups: set[str] = set()
        for index, item in enumerate(NAV_ITEMS):
            allowed = item.permission is None or auth_service.can(item.permission)
            self.buttons[index].setVisible(allowed)
            if allowed:
                visible_groups.add(item.group)
        for heading in self._group_labels:
            group = heading.text().title()
            heading.setVisible(group in visible_groups and not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        for button in self.buttons:
            button.set_collapsed(collapsed)
        self.lbl_brand.setVisible(not collapsed)
        self.lbl_business.setVisible(not collapsed)
        self.lbl_user.setVisible(not collapsed)
        self.lbl_role.setVisible(not collapsed)
        self.lbl_version.setVisible(not collapsed)
        self.btn_logout.setVisible(not collapsed)
        self.apply_permissions()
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

    def index_of(self, label: str) -> int:
        """Posición de una sección por su nombre. -1 si no existe."""
        for index, item in enumerate(NAV_ITEMS):
            if item.label == label:
                return index
        return -1


def _group_style(compact: bool) -> str:
    padding = "6px 12px 0 12px" if compact else "12px 12px 4px 12px"
    return f"color:#8A8F99; font-size:11px; font-weight:600; letter-spacing:1px; padding:{padding};"


def _repolish(widget, prop: str, on: bool) -> None:
    """Cambia una propiedad que la hoja de estilos usa como selector."""
    widget.setProperty(prop, "true" if on else "false")
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _initials(name: str) -> str:
    parts = [p for p in name.split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[-1][0]).upper()
