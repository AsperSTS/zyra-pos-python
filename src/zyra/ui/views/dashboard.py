"""Dashboard: cómo va el negocio y qué hay que atender.

## Orden de lectura

La pantalla responde tres preguntas en el orden en que el dueño se las hace:

1. **¿Cómo voy?** — la cifra de ventas en la tarjeta oscura, con su tendencia
   contra el mismo tramo del período anterior. Es la única tarjeta que
   destaca: si todo destaca, nada destaca.
2. **¿Qué tengo que hacer?** — "Necesita tu atención", a la derecha de la
   gráfica, con un botón que lleva a resolver cada cosa.
3. **¿Qué se está vendiendo?** — productos, categorías, formas de pago y las
   últimas ventas.

Toda la información sale de `dashboard_service.load()` en una sola llamada. La
vista no arma consultas.

## Sólo se refresca cuando se ve

El dashboard anterior consultaba la base cada minuto **aunque estuvieras en
otra pantalla**. Ahora el temporizador arranca al entrar y se detiene al salir.
"""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from zyra.config.settings import get_settings
from zyra.config.theme import INK, SPACE, SUCCESS, Breakpoint
from zyra.core.formatting import (
    fmt_date_long,
    fmt_money,
    fmt_percent,
    fmt_qty,
    fmt_relative,
    greeting_for,
)
from zyra.services import auth_service, dashboard_service
from zyra.services.dashboard_service import PERIOD_LABELS, PERIOD_TODAY, DashboardData
from zyra.ui.helpers import ALIGN_RIGHT, cell, centered, clear_layout, label, money_cell
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    AlertRow,
    Badge,
    Button,
    Card,
    EmptyState,
    KPICard,
    MplCanvas,
    SectionCard,
    SegmentedControl,
    ShareRow,
    StyledTable,
)
from zyra.ui.widgets.charts import draw_bars

PAYMENT_TONES = {"efectivo": "success", "tarjeta": "info", "transferencia": "neutral", "fiado": "warning"}

SERIES_TITLES = {
    "hoy": "Ventas por hora",
    "semana": "Ventas por día",
    "mes": "Ventas por día del mes",
    "anio": "Ventas por mes",
}


class DashboardView(BaseView):
    #: El dashboard pide ir a otra sección por su nombre ("Caja", "Créditos").
    navigate_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._period = PERIOD_TODAY
        self._data: DashboardData | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        container = QWidget()
        # Con selector, no `setStyleSheet("background:transparent;")` a secas:
        # una hoja local sin selector **se hereda a todos los hijos** y le gana
        # a la global. Así la tarjeta oscura salía blanca con el número en
        # blanco, y el período seleccionado quedaba invisible.
        container.setObjectName("DashboardContent")
        container.setStyleSheet("QWidget#DashboardContent { background: transparent; }")
        scroll.viewport().setObjectName("DashboardViewport")
        scroll.viewport().setStyleSheet("QWidget#DashboardViewport { background: transparent; }")
        self._root = QVBoxLayout(container)
        padding = self.breakpoint.content_padding
        self._root.setContentsMargins(padding, SPACE[5], padding, padding)
        self._root.setSpacing(SPACE[5])
        scroll.setWidget(container)

        self._root.addLayout(self._build_header())

        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(SPACE[4])
        self._root.addLayout(self.kpi_grid)

        self._root.addLayout(self._build_middle())
        self._root.addLayout(self._build_breakdowns())
        self._root.addLayout(self._build_bottom())
        self._root.addStretch()

        self._timer = QTimer(self)
        self._timer.setInterval(max(15, get_settings().dashboard_refresh_seconds) * 1000)
        self._timer.timeout.connect(self.refresh)

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        column = QVBoxLayout()
        column.setSpacing(2)
        self.lbl_greeting = label("", role="title")
        column.addWidget(self.lbl_greeting)

        meta = QHBoxLayout()
        meta.setSpacing(SPACE[3])
        self.lbl_date = label("", role="subtitle")
        meta.addWidget(self.lbl_date)
        self.badge_register = Badge("", "neutral")
        meta.addWidget(self.badge_register)
        meta.addStretch()
        column.addLayout(meta)
        row.addLayout(column, 1)

        self.segmented = SegmentedControl(list(PERIOD_LABELS.items()), PERIOD_TODAY)
        self.segmented.changed.connect(self._on_period)
        row.addWidget(self.segmented, 0, Qt.AlignVCenter)
        return row

    def _build_middle(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.chart_card = SectionCard("Ventas por hora", "", "reportes")
        self.lbl_busiest = label("", role="caption")
        self.chart_card.header_layout().addWidget(self.lbl_busiest)
        self.canvas = MplCanvas(7, 2.8)
        self.canvas.setMinimumHeight(260)
        self.chart_card.content_layout().addWidget(self.canvas)
        row.addWidget(self.chart_card, 5)

        self.alerts_card = SectionCard("Necesita tu atención", "", "alerta")
        self.alerts_layout = QVBoxLayout()
        self.alerts_layout.setSpacing(SPACE[2])
        self.alerts_card.content_layout().addLayout(self.alerts_layout)
        self.alerts_card.content_layout().addStretch()
        self.alerts_card.setMinimumWidth(320)
        row.addWidget(self.alerts_card, 3)
        return row

    def _build_breakdowns(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.top_card = SectionCard("Lo más vendido", "Por ingresos", "estrella")
        self.tbl_top = StyledTable(["PRODUCTO", "PIEZAS", "VENTAS"], stretch_column=0, numeric_columns=(1, 2))
        self.tbl_top.setMinimumHeight(250)
        self.top_card.content_layout().addWidget(self.tbl_top)
        self.empty_top = EmptyState("estrella", "Sin ventas todavía", "Aquí verás lo que más se vende.")
        self.top_card.content_layout().addWidget(self.empty_top)
        row.addWidget(self.top_card, 4)

        self.categories_card = SectionCard("Por categoría", "Participación en ventas", "etiqueta")
        self.categories_layout = QVBoxLayout()
        self.categories_layout.setSpacing(SPACE[3])
        self.categories_card.content_layout().addLayout(self.categories_layout)
        self.categories_card.content_layout().addStretch()
        row.addWidget(self.categories_card, 3)

        self.payments_card = SectionCard("Formas de pago", "Cómo te pagan", "billetera")
        self.payments_layout = QVBoxLayout()
        self.payments_layout.setSpacing(SPACE[3])
        self.payments_card.content_layout().addLayout(self.payments_layout)
        self.payments_card.content_layout().addStretch()
        row.addWidget(self.payments_card, 3)
        return row

    def _build_bottom(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.recent_card = SectionCard("Últimas ventas", "Lo que acaba de pasar", "ticket")
        self.tbl_recent = StyledTable(
            ["CUÁNDO", "TICKET", "ARTÍCULOS", "PAGO", "CAJERO", "TOTAL"],
            stretch_column=0,
            numeric_columns=(2, 5),
        )
        self.tbl_recent.setMinimumHeight(260)
        self.recent_card.content_layout().addWidget(self.tbl_recent)
        self.empty_recent = EmptyState("ticket", "Todavía no hay ventas", "Cobra la primera desde el Punto de Venta.")
        self.recent_card.content_layout().addWidget(self.empty_recent)
        row.addWidget(self.recent_card, 5)

        row.addWidget(self._build_quick_actions(), 3)
        return row

    def _build_quick_actions(self) -> Card:
        """Accesos directos a lo que más se hace. Botones grandes (Fitts)."""
        card = SectionCard("Accesos rápidos", "Lo que más se usa", "flecha_arriba_derecha")
        grid = QGridLayout()
        grid.setSpacing(SPACE[3])

        acciones = [
            ("Cobrar", "venta", "Punto de Venta", "vender", "primary"),
            ("Caja", "caja", "Caja", "abrir_caja", "dark"),
            ("Crédito", "creditos", "Créditos", "cobrar_fiado", "secondary"),
            ("Inventario", "inventario", "Inventario", None, "secondary"),
            ("Gasto", "gastos", "Gastos", "registrar_gasto", "secondary"),
            ("Reportes", "reportes", "Reportes", "ver_reportes", "secondary"),
        ]
        self._quick_buttons: list[tuple[Button, str | None]] = []
        for position, (text, icon, target, permission, variant) in enumerate(acciones):
            button = Button(text, icon, variant=variant)
            button.setMinimumHeight(48)
            button.clicked.connect(lambda _c=False, t=target: self.navigate_requested.emit(t))
            grid.addWidget(button, position // 2, position % 2)
            self._quick_buttons.append((button, permission))

        card.content_layout().addLayout(grid)
        card.content_layout().addStretch()
        return card

    # ── Ciclo de vida ────────────────────────────────────────────────────

    def on_enter(self) -> None:
        self.refresh()
        self._timer.start()

    def on_leave(self) -> None:
        self._timer.stop()

    def notify_changed(self) -> None:
        """Otra pantalla cambió los números (una venta, un abono).

        Si el dashboard está a la vista se recarga; si no, se deja para cuando
        se entre. Recargar algo que nadie está viendo es consultar la base de
        gratis.
        """
        if self.isVisible():
            self.refresh()

    def _on_period(self, period: str) -> None:
        self._period = period
        self.refresh()

    def refresh(self) -> None:
        try:
            self._data = dashboard_service.load(self._period)
        except Exception:
            # Una consulta rota no puede tumbar la pantalla principal.
            logger.exception("Error cargando el dashboard")
            return

        data = self._data
        self._render_header(data)
        self._render_kpis(data)
        self._render_chart(data)
        self._render_alerts(data)
        self._render_top(data)
        self._render_shares(data)
        self._render_recent(data)
        self._render_quick_actions()

    # ── Pintado ──────────────────────────────────────────────────────────

    def _render_header(self, data: DashboardData) -> None:
        session = auth_service.current()
        nombre = session.name.split()[0].title() if session else ""
        self.lbl_greeting.setText(f"{greeting_for()}, {nombre}" if nombre else greeting_for())
        self.lbl_date.setText(fmt_date_long().capitalize())

        abierta = data.register_open
        self.badge_register.setText("● Caja abierta" if abierta else "● Caja cerrada")
        self.badge_register.setProperty("badge", "success" if abierta else "danger")
        from zyra.ui.stylesheet import repolish

        repolish(self.badge_register)

    def _render_kpis(self, data: DashboardData) -> None:
        clear_layout(self.kpi_grid)
        comparacion = data.window.comparison_label

        cards = [
            KPICard(
                f"Ventas · {data.window.label.lower()}",
                fmt_money(data.revenue.value),
                "cobrar",
                trend=data.revenue.change_pct,
                subtitle=comparacion if data.revenue.change_pct is not None else "sin período para comparar",
                hero=True,
            ),
            KPICard(
                "Tickets",
                fmt_qty(data.tickets.value),
                "ticket",
                trend=data.tickets.change_pct,
                subtitle=f"{fmt_qty(data.items_sold)} artículos",
            ),
            KPICard(
                "Ticket promedio",
                fmt_money(data.avg_ticket.value),
                "billetera",
                trend=data.avg_ticket.change_pct,
                subtitle="por venta",
            ),
        ]
        if data.profit is not None:
            cards.append(
                KPICard(
                    "Utilidad",
                    fmt_money(data.profit.value),
                    "sube",
                    tone="success",
                    trend=data.profit.change_pct,
                    subtitle=f"margen {fmt_percent(data.margin_pct)}",
                )
            )

        # Por el ancho real del contenido, no el de la ventana: la barra
        # lateral se come ~230 px y con el breakpoint de ventana salían 2
        # columnas donde caben 4.
        columns = 4 if self.width() >= 980 else 2
        for index, card in enumerate(cards):
            self.kpi_grid.addWidget(card, index // columns, index % columns)
        for column in range(columns):
            self.kpi_grid.setColumnStretch(column, 1)

    def _render_chart(self, data: DashboardData) -> None:
        if self.chart_card.title_label is not None:
            self.chart_card.title_label.setText(SERIES_TITLES.get(data.window.key, "Ventas"))

        self.lbl_busiest.setText(f"Hora pico: {data.busiest_hour}" if data.busiest_hour else "")
        draw_bars(
            self.canvas,
            [p.label for p in data.series],
            [p.value for p in data.series],
            [p.is_current for p in data.series],
        )

    def _render_alerts(self, data: DashboardData) -> None:
        clear_layout(self.alerts_layout)
        if not data.alerts:
            ok = QFrame()
            ok.setObjectName("ZyraSoft")
            layout = QHBoxLayout(ok)
            layout.setContentsMargins(SPACE[3], SPACE[3], SPACE[3], SPACE[3])
            from zyra.ui.widgets import IconBadge

            layout.addWidget(IconBadge("ok", "success", 36))
            text = label("Todo en orden. Nada urgente por ahora.")
            text.setStyleSheet(f"font-weight:700; color:{SUCCESS};")
            layout.addWidget(text, 1)
            self.alerts_layout.addWidget(ok)
            return

        for alert in data.alerts[:5]:
            row = AlertRow(alert.title, alert.detail, alert.severity, alert.target, alert.action_label)
            row.action.connect(self.navigate_requested.emit)
            self.alerts_layout.addWidget(row)

    def _render_top(self, data: DashboardData) -> None:
        productos = data.top_products
        self.tbl_top.setVisible(bool(productos))
        self.empty_top.setVisible(not productos)
        self.tbl_top.setRowCount(len(productos))
        for row, producto in enumerate(productos):
            nombre = cell(producto.name, bold=row == 0)
            self.tbl_top.setItem(row, 0, nombre)
            self.tbl_top.setItem(row, 1, cell(fmt_qty(producto.units), align=ALIGN_RIGHT))
            revenue = money_cell(producto.revenue, bold=True)
            if producto.profit is not None:
                revenue.setToolTip(f"Utilidad: {fmt_money(producto.profit)}")
            self.tbl_top.setItem(row, 2, revenue)

    def _render_shares(self, data: DashboardData) -> None:
        clear_layout(self.categories_layout)
        if not data.categories:
            self.categories_layout.addWidget(label("Sin ventas en este período.", role="caption"))
        for index, share in enumerate(data.categories):
            self.categories_layout.addWidget(
                ShareRow(share.name.title(), fmt_money(share.revenue), share.share_pct, "dark" if index == 0 else "neutral")
            )

        clear_layout(self.payments_layout)
        if not data.payments:
            self.payments_layout.addWidget(label("Sin ventas en este período.", role="caption"))
        for index, share in enumerate(data.payments):
            self.payments_layout.addWidget(
                ShareRow(share.label, fmt_money(share.total), share.share_pct, "lime" if index == 0 else "neutral")
            )

    def _render_recent(self, data: DashboardData) -> None:
        ventas = data.recent_sales
        self.tbl_recent.setVisible(bool(ventas))
        self.empty_recent.setVisible(not ventas)
        self.tbl_recent.setRowCount(len(ventas))
        for row, venta in enumerate(ventas):
            self.tbl_recent.setItem(row, 0, cell(fmt_relative(venta.date), tooltip=f"{venta.date:%d/%m/%Y %H:%M}"))
            self.tbl_recent.setItem(row, 1, cell(f"#{venta.id}"))
            self.tbl_recent.setItem(row, 2, cell(str(venta.items), align=ALIGN_RIGHT))
            self.tbl_recent.setCellWidget(row, 3, centered(Badge(venta.method_label, PAYMENT_TONES.get(venta.method, "neutral")), align_left=True))
            self.tbl_recent.setItem(row, 4, cell(venta.user_name.title()))
            self.tbl_recent.setItem(row, 5, money_cell(venta.total, color=INK, bold=True))

    def _render_quick_actions(self) -> None:
        for button, permission in self._quick_buttons:
            button.setVisible(permission is None or auth_service.can(permission))

    # ── Responsive ───────────────────────────────────────────────────────

    def on_breakpoint_changed(self, breakpoint: Breakpoint, previous: Breakpoint | None) -> None:
        padding = breakpoint.content_padding
        self._root.setContentsMargins(padding, SPACE[5], padding, padding)

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        # Las columnas de KPIs dependen del ancho del contenido: se recalculan
        # sólo cuando cruzan el umbral, no en cada píxel.
        columns = 4 if self.width() >= 980 else 2
        if self._data is not None and columns != getattr(self, "_kpi_columns", None):
            self._kpi_columns = columns
            self._render_kpis(self._data)

