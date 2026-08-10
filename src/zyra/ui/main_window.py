"""Ventana principal: sidebar + stack de vistas."""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QWidget,
)

from zyra import APP_NAME
from zyra.config.settings import get_settings
from zyra.config.theme import Breakpoint, breakpoint_for
from zyra.services import auth_service
from zyra.ui.helpers import confirm, inform, warn
from zyra.ui.responsive import ResponsiveMixin
from zyra.ui.sidebar import NAV_ITEMS, Sidebar
from zyra.ui.views import (
    DashboardView,
    ExpensesView,
    InsightsView,
    InventoryView,
    LoansView,
    POSView,
    ReportsView,
)

PAGE_POS = 0
PAGE_DASHBOARD = 1


class MainWindow(ResponsiveMixin, QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        settings = get_settings()
        self.setWindowTitle(f"{APP_NAME} — {settings.business_name}")
        # Mínimo real, no 1280: en una laptop de 13" con escalado, 1280 no cabe.
        self.setMinimumSize(940, 620)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar(settings.business_name)
        self.sidebar.nav_changed.connect(self.navigate)
        self.sidebar.logout_requested.connect(self._logout)

        self.stack = QStackedWidget()

        # El dashboard se crea primero: POS y Fiados le avisan cuando cambian
        # los números. El orden debe coincidir con NAV_ITEMS.
        self.dashboard = DashboardView()
        self.views = [
            POSView(on_sale_done=self.dashboard.refresh),
            self.dashboard,
            InsightsView(),
            InventoryView(),
            LoansView(on_change=self.dashboard.refresh),
            ReportsView(),
            ExpensesView(),
        ]
        for view in self.views:
            self.stack.addWidget(view)

        root.addWidget(self.sidebar)
        root.addWidget(self.stack, 1)

        for index, item in enumerate(NAV_ITEMS):
            QShortcut(QKeySequence(item.shortcut), self, lambda i=index: self.navigate(i))

        self.sidebar.apply_permissions()
        self.sidebar.refresh_user()
        self.apply_breakpoint(breakpoint_for(self.width()))
        self._current_index = -1
        self.navigate(self._first_allowed_page())

        self._install_idle_watch()

    # ── Bloqueo por inactividad ──────────────────────────────────────────

    def _install_idle_watch(self) -> None:
        """Vigila la inactividad y cierra la sesión sola.

        El riesgo: el cajero se va a comer con la sesión abierta y quien llegue
        puede vender o ver los números a su nombre. Se revisa cada minuto en
        vez de con cada tecla porque el costo de comprobar es cero y así el
        timer no compite con el teclado en la caja.
        """
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(60_000)
        self._idle_timer.timeout.connect(self._check_idle)
        self._idle_timer.start()

        # Cualquier interacción real cuenta como actividad.
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - API de Qt
        if event.type() in (
            QEvent.KeyPress,
            QEvent.MouseButtonPress,
            QEvent.Wheel,
        ):
            auth_service.touch()
        return super().eventFilter(watched, event)

    def _check_idle(self) -> None:
        if not auth_service.is_expired():
            return
        minutes = auth_service.idle_minutes()
        logger.info(f"Sesión expirada tras {minutes:.0f} min de inactividad.")
        self._idle_timer.stop()
        inform(
            self,
            "Sesión cerrada",
            f"Se cerró la sesión por {minutes:.0f} minutos sin actividad.\n\n"
            "Vuelve a entrar con tu PIN.",
        )
        auth_service.logout()
        self.close()

    # ── Navegación ───────────────────────────────────────────────────────

    def _first_allowed_page(self) -> int:
        """La primera sección que el rol sí puede abrir."""
        for index, item in enumerate(NAV_ITEMS):
            if item.permission is None or auth_service.can(item.permission):
                return index
        return PAGE_DASHBOARD

    def navigate(self, index: int) -> None:
        """Cambia de sección y recarga la vista destino.

        Cada vista implementa `refresh()`; la ventana ya no necesita saber que
        una se llama `_load` y otra `refresh_data`.
        """
        if not (0 <= index < len(self.views)):
            return

        item = NAV_ITEMS[index]
        if item.permission and not auth_service.can(item.permission):
            warn(
                self,
                "Sin permiso",
                f"Tu rol no tiene acceso a {item.label}.\n"
                "Pídeselo al administrador.",
            )
            return

        if self._current_index >= 0 and self._current_index != index:
            self.views[self._current_index].on_leave()

        self.stack.setCurrentIndex(index)
        self.sidebar.set_active(index)
        self._current_index = index
        self.views[index].on_enter()

    # ── Sesión ───────────────────────────────────────────────────────────

    def _logout(self) -> None:
        pending = [
            tab for tab in getattr(self.views[PAGE_POS], "sale_tabs", [])
            if not tab.cart.is_empty()
        ]
        if pending and not confirm(
            self,
            "Hay tickets sin cobrar",
            f"{len(pending)} ticket(s) tienen artículos sin cobrar.\n\n"
            "¿Cerrar sesión de todos modos?",
            dangerous=True,
        ):
            return

        auth_service.logout()
        logger.info("Sesión cerrada desde la ventana principal.")
        self.close()

    # ── Responsive ───────────────────────────────────────────────────────

    def apply_breakpoint(self, breakpoint: Breakpoint) -> None:
        self.sidebar.apply_breakpoint(breakpoint)

    def on_breakpoint_changed(
        self, breakpoint: Breakpoint, previous: Breakpoint | None
    ) -> None:
        self.apply_breakpoint(breakpoint)
        logger.debug(f"Breakpoint: {breakpoint.name} ({self.width()}px)")
