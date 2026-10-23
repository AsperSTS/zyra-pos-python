"""Ventana principal: sidebar + stack de vistas."""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from zyra import APP_NAME
from zyra.config.paths import demo_mode
from zyra.config.settings import get_settings
from zyra.config.shortcuts import NAV_SHORTCUTS
from zyra.config.theme import SIDEBAR_COMPACT_BELOW, Breakpoint, breakpoint_for
from zyra.services import auth_service
from zyra.ui.helpers import confirm, inform, warn
from zyra.ui.responsive import ResponsiveMixin
from zyra.ui.sidebar import NAV_ITEMS, Sidebar
from zyra.ui.views import (
    CashView,
    DashboardView,
    ExpensesView,
    InsightsView,
    InventoryView,
    LoansView,
    POSView,
    ReportsView,
    SettingsView,
)

PAGE_POS = 0
PAGE_CASH = 1
PAGE_DASHBOARD = 2
PAGE_INSIGHTS = 3
PAGE_INVENTORY = 4
PAGE_LOANS = 5
PAGE_REPORTS = 6
PAGE_EXPENSES = 7
PAGE_SETTINGS = 8

class MainWindow(ResponsiveMixin, QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        settings = get_settings()
        self.setWindowTitle(f"{APP_NAME} — {settings.business_name}" +
                            (" — DEMO · datos ficticios" if demo_mode() else ""))
        # Mínimo real, no 1280: en una laptop de 13" con escalado, 1280 no cabe.
        self.setMinimumWidth(940)

        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = Sidebar(settings.business_name)
        self.sidebar.nav_changed.connect(self.navigate)
        self.sidebar.logout_requested.connect(self._logout)

        self.stack = QStackedWidget()
        # La pila no le pide altura a la ventana: si una pantalla es más alta que el
        # espacio, se ve en la prueba de desbordes en vez de estirar la ventana
        # fuera de la pantalla.
        self.stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)

        # El tablero se crea primero: POS y Fiados le avisan cuando cambian los números. El orden debe coincidir con NAV_ITEMS.
        # Todas las pantallas se arman aquí, ANTES de mostrar la ventana. Se probó armarlas bajo demanda y en segundo plano
        # (arranque ~0.5 s más rápido), pero construir pantallas pesadas con la ventana ya visible y activa produjo cierres
        # inesperados intermitentes en Qt; en una caja registradora la estabilidad vale más que medio segundo.
        self.dashboard = DashboardView()
        self.dashboard.navigate_requested.connect(self.navigate_to)
        self.cash = CashView(on_change=self.dashboard.notify_changed)
        self.pos = POSView(
            on_sale_done=self.dashboard.notify_changed,
            on_register_needed=self.cash.open_register,
        )
        self.views = [
            self.pos,
            self.cash,
            self.dashboard,
            InsightsView(),
            InventoryView(),
            LoansView(on_change=self.dashboard.notify_changed),
            ReportsView(),
            ExpensesView(),
            SettingsView(),
        ]
        for view in self.views:
            self.stack.addWidget(view)
        self.views[PAGE_SETTINGS].branding_changed.connect(self.sidebar.refresh_brand)

        root.addWidget(self.sidebar)
        root.addWidget(self.stack, 1)

        for index, item in enumerate(NAV_ITEMS):
            QShortcut(QKeySequence(item.shortcut), self, lambda i=index: self.navigate(i))
        # F1–F4 como la barra de Eleventa: el cajero que viene de ahí las
        # busca antes que Ctrl+número.
        for key, section in NAV_SHORTCUTS:
            QShortcut(QKeySequence(key), self, lambda s=section: self.navigate_to(s))

        self.sidebar.apply_permissions()
        self.sidebar.refresh_user()
        self.apply_breakpoint(breakpoint_for(self.width()))
        self._current_index = -1
        self.navigate(self._first_allowed_page())

        self._install_checkpoint()
        self._install_idle_watch()
        self._restore_geometry(settings)

    # ── Tamaño de la ventana ─────────────────────────────────────────────

    def _restore_geometry(self, settings) -> None:
        """Abre del tamaño en que se cerró la última vez."""
        # La barra debe estar compacta ANTES de mostrar la ventana. Si no, Qt le impone
        # su altura normal (~650 px) y una ventana de 543 px abre más alta que la pantalla.
        if settings.window_maximized or settings.window_width <= 0:
            screen = self.screen().availableGeometry() if self.screen() else None
            self.sidebar.set_compact(screen is not None and screen.height() < SIDEBAR_COMPACT_BELOW)
            self.showMaximized()
            return
        self.sidebar.set_compact(settings.window_height < SIDEBAR_COMPACT_BELOW)
        screen = self.screen().availableGeometry() if self.screen() else None
        width = settings.window_width
        height = settings.window_height
        if screen is not None:
            # La pantalla pudo cambiar (otro monitor, otra resolución): si no
            # cabe, se abre maximizada en vez de fuera de la vista.
            if width > screen.width() or height > screen.height():
                self.showMaximized()
                return
        self.resize(width, height)

    def _save_geometry(self) -> None:
        settings = get_settings()
        settings.window_maximized = self.isMaximized()
        if not self.isMaximized():
            settings.window_width = self.width()
            settings.window_height = self.height()
        try:
            settings.save()
        except OSError as exc:
            # Que no se pueda guardar el tamaño no es motivo para no cerrar.
            logger.warning(f"No se pudo guardar el tamaño de la ventana: {exc}")

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        self.sidebar.set_compact(self.height() < SIDEBAR_COMPACT_BELOW)

    def closeEvent(self, event):  # noqa: N802 - API de Qt
        if self._current_index >= 0:
            self.views[self._current_index].on_leave()
        self._checkpoint_timer.stop()
        if self._idle_timer is not None:
            self._idle_timer.stop()
            QApplication.instance().removeEventFilter(self)
        self._save_geometry()
        super().closeEvent(event)

    # ── Persistencia periódica ───────────────────────────────────────────

    def _install_checkpoint(self) -> None:
        """Vuelca el WAL al archivo principal cada tantos minutos.

        En modo WAL, las escrituras recientes viven en `zyra.db-wal`. Si se va
        la luz, SQLite recupera las transacciones confirmadas al reabrir.
        El checkpoint limita el tamaño del WAL; no determina cada cuánto se
        guardan las ventas ni permite copiar sólo el .db como respaldo.

        Es barato: si no hay nada que volcar, no hace nada.
        """
        minutes = max(1, get_settings().checkpoint_minutes)
        self._checkpoint_timer = QTimer(self)
        self._checkpoint_timer.setInterval(minutes * 60_000)
        self._checkpoint_timer.timeout.connect(self._checkpoint)
        self._checkpoint_timer.start()
        logger.debug(f"Checkpoint automático cada {minutes} min.")

    def _checkpoint(self) -> None:
        try:
            from zyra.data.database import get_db

            get_db().checkpoint()
        except Exception:
            # Un checkpoint fallido no puede interrumpir una venta.
            logger.exception("Checkpoint automático fallido")

    # ── Bloqueo por inactividad ──────────────────────────────────────────

    def _install_idle_watch(self) -> None:
        """Cierra la sesión sola tras un rato sin actividad.

        **Desactivado por defecto.** Cerrar la sesión cada 15 minutos era
        tedioso y no protegía gran cosa: quien quisiera hacer algo indebido
        sólo tenía que volver a teclear el PIN. El control real es el corte de
        caja. Esto queda para quien tenga la caja en un lugar expuesto.
        """
        if get_settings().session_timeout_minutes <= 0:
            self._idle_timer = None
            return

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
        if self._idle_timer is not None:
            self._idle_timer.stop()
        inform(
            self,
            "Sesión cerrada",
            f"Se cerró la sesión por {minutes:.0f} minutos sin actividad.\n\n"
            "Vuelva a ingresar con su PIN.",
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

    def navigate_to(self, label: str) -> None:
        """Navega por el nombre de la sección ("Caja", "Créditos")."""
        index = self.sidebar.index_of(label)
        if index >= 0:
            self.navigate(index)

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
                f"Su rol no tiene acceso a {item.label}.\n"
                "Solicítelo al administrador.",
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
