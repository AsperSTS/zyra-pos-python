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

## Todo cabe en la pantalla

Antes la pantalla medía más que el monitor y había que hacer scroll para ver
las alertas: en una caja con un monitor de 1366×768 lo importante quedaba
abajo, fuera de la vista. Ahora el encabezado y las cifras están siempre
visibles y lo demás se reparte en **tres pestañas** que llenan el alto que
sobra, sin scroll de pantalla.

## Sólo se refresca cuando se ve

El dashboard anterior consultaba la base cada minuto **aunque estuvieras en
otra pantalla**. Ahora el temporizador arranca al entrar y se detiene al salir.
"""

from __future__ import annotations

from functools import partial

from loguru import logger
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.paths import demo_mode
from zyra.config.settings import get_settings
from zyra.config.theme import (
    INK,
    SPACE,
    Breakpoint,
)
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
from zyra.ui.data_refresh import DataRefreshController
from zyra.ui.helpers import ALIGN_RIGHT, cell, centered, clear_layout, label, money_cell
from zyra.ui.pdf_export import PdfExportController
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    Badge,
    Button,
    Card,
    IconButton,
    EmptyState,
    KPICard,
    MplCanvas,
    SecondaryButton,
    SectionCard,
    SegmentedControl,
    ShareRow,
    StyledCombo,
    StyledTable,
    scroll_list,
)
from zyra.ui.widgets.alerts import AlertList
from zyra.ui.widgets.charts import CategoryDonut, draw_bars
from zyra.ui.widgets.data_state import (
    DataState,
    financial_guide,
    metric_description,
    metric_period,
)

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
        self._period = "anio" if demo_mode() == "year" else PERIOD_TODAY
        self._data: DashboardData | None = None
        self._refreshing = False
        self._pdf_export = PdfExportController(self)
        self._queries = DataRefreshController(self)
        self._queries.ready.connect(self._receive_data)
        self._queries.failed.connect(self._query_failed)

        # Con selector, no `setStyleSheet("background:transparent;")` a secas:
        # una hoja local sin selector **se hereda a todos los hijos** y le gana
        # a la global. Así la tarjeta oscura salía blanca con el número en
        # blanco, y el período seleccionado quedaba invisible.
        self.setObjectName("DashboardContent")
        self.setStyleSheet("QWidget#DashboardContent { background: transparent; }")
        self._root = QVBoxLayout(self)
        padding = self.breakpoint.content_padding
        self._root.setContentsMargins(padding, SPACE[4], padding, padding)
        self._root.setSpacing(SPACE[4])

        self._root.addLayout(self._build_header())

        self.data_state = DataState()
        self.data_state.retry.connect(self.refresh)
        self._root.addWidget(self.data_state, 1)

        self.kpi_grid = QGridLayout()
        self.kpi_grid.setSpacing(SPACE[3])
        self.data_state.content_layout.addLayout(self.kpi_grid)

        # Tres pestañas en vez de una página larga: lo de abajo ya no se
        # descubre haciendo scroll, se ve que existe.
        self.tabs = QTabWidget()
        self.tabs.addTab(_page(self._build_middle()), "Vista general")
        self.tabs.addTab(_page(self._build_breakdowns()), "Productos más vendidos")
        self.tabs.addTab(_page(self._build_bottom()), "Últimas ventas")
        self.tabs.addTab(financial_guide(), "Cómo leer las cifras")
        self.data_state.content_layout.addWidget(self.tabs, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(max(15, get_settings().dashboard_refresh_seconds) * 1000)
        self._timer.timeout.connect(self._auto_refresh)
        self._drawn_at = 0.0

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
        self.lbl_date = label("", role="caption")
        self.lbl_date.setWordWrap(False)
        self.lbl_date.setMinimumHeight(26)
        meta.addWidget(self.lbl_date)
        self.badge_register = Badge("", "neutral")
        meta.addWidget(self.badge_register)
        meta.addStretch()
        column.addLayout(meta)
        row.addLayout(column, 1)

        self.segmented = SegmentedControl(list(PERIOD_LABELS.items()), self._period)
        self.segmented.changed.connect(self._on_period)
        row.addWidget(self.segmented, 0, Qt.AlignVCenter)
        self.btn_pdf = SecondaryButton("PDF", "exportar")
        self.btn_pdf.setAccessibleName("Guardar reporte del negocio en PDF")
        self.btn_pdf.setToolTip("Cifras, gráficas, productos y avisos del período")
        # Solo se oculta si no hay permiso: `setVisible(True)` en un botón sin padre aún lo abre como ventana suelta.
        if not auth_service.can("ver_reportes"):
            self.btn_pdf.hide()
        self.btn_pdf.setEnabled(False)
        self.btn_pdf.clicked.connect(self._save_pdf)
        row.addWidget(self.btn_pdf)
        # Solo ícono: la fila del encabezado ya está llena a anchos chicos.
        self.btn_seasons = IconButton("reportes", "Temporadas: qué meses venden más o menos que un mes normal", "secondary")
        if not auth_service.can("ver_reportes"):
            self.btn_seasons.hide()
        self.btn_seasons.clicked.connect(self._show_seasons)
        row.addWidget(self.btn_seasons)
        return row

    def _show_seasons(self) -> None:
        from zyra.ui.dialogs import SeasonsDialog

        SeasonsDialog(self).exec()

    def _build_middle(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.chart_card = SectionCard("Ventas por hora", "", "reportes")
        self.lbl_busiest = label("", role="caption")
        self.chart_card.header_layout().addWidget(self.lbl_busiest)
        self.canvas = MplCanvas(7, 2.6)
        self.canvas.setMinimumHeight(100)
        self.chart_card.content_layout().addWidget(self.canvas)
        row.addWidget(self.chart_card, 4)

        self.overview_categories = SectionCard("Categorías", "Ventas brutas", "etiqueta")
        self.category_donut = CategoryDonut()
        self.overview_categories.content_layout().addWidget(self.category_donut, 1)
        row.addWidget(self.overview_categories, 3)

        self.alerts_card = SectionCard("Necesita atención", "Avisos actuales · despliega el detalle", "alerta")
        self.alert_list = AlertList()
        self.alert_list.action.connect(self.navigate_requested)
        self.alerts_card.content_layout().addWidget(self.alert_list, 1)
        row.addWidget(self.alerts_card, 4)
        return row

    def _build_breakdowns(self) -> QVBoxLayout:
        row = QVBoxLayout()
        row.setSpacing(SPACE[2])
        self.lbl_product_period = label("", role="caption")
        self.lbl_product_period.setWordWrap(True)
        row.addWidget(self.lbl_product_period)
        self.breakdown_tabs = QTabWidget()

        self.top_card = SectionCard("Ranking por ingresos netos", "Hasta 5 productos · incluye devoluciones e inactivos", "estrella")
        self.tbl_top = StyledTable(["PRODUCTO", "CANTIDAD", "INGRESOS", "UTILIDAD", "STOCK"], stretch_column=0, numeric_columns=(1, 2, 3, 4))
        self.tbl_top.setMinimumHeight(60)
        self.tbl_top.setAccessibleName("Productos ordenados por ingresos netos")
        self.top_card.content_layout().addWidget(self.tbl_top, 1)
        self.lbl_product_totals = label("", role="caption")
        self.lbl_product_totals.setWordWrap(True)
        self.top_card.content_layout().addWidget(self.lbl_product_totals)
        self.empty_top = EmptyState("estrella", "Sin movimientos en este período", "Las ventas y devoluciones aparecerán aquí.")
        self.top_card.content_layout().addWidget(self.empty_top)
        self.breakdown_tabs.addTab(self.top_card, "Ranking")

        evolution = SectionCard("Evolución por producto", "Ingresos netos · costo histórico en la utilidad", "reportes")
        self.cmb_product = StyledCombo(min_width=120)
        self.cmb_product.setAccessibleName("Producto para consultar su evolución")
        self.cmb_product.setSizeAdjustPolicy(StyledCombo.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_product.currentIndexChanged.connect(self._render_product_evolution)
        # En el encabezado de la tarjeta (a la derecha del título), no en su propio renglón: a 543 px de alto no cabe uno más.
        evolution.header_layout().addWidget(self.cmb_product)
        self.product_canvas = MplCanvas(7, 2.6)
        self.product_canvas.setMinimumHeight(60)
        evolution.content_layout().addWidget(self.product_canvas, 1)
        self.breakdown_tabs.addTab(evolution, "Evolución")

        self.categories_card = SectionCard("Por categoría", "Participación en ventas", "etiqueta")
        self.categories_scroll, self.categories_layout = scroll_list()
        self.categories_card.content_layout().addWidget(self.categories_scroll, 1)
        self.breakdown_tabs.addTab(self.categories_card, "Categorías")

        self.payments_card = SectionCard("Formas de pago", "Ventas netas · método original", "billetera")
        self.payments_scroll, self.payments_layout = scroll_list()
        self.payments_card.content_layout().addWidget(self.payments_scroll, 1)
        self.breakdown_tabs.addTab(self.payments_card, "Formas de pago")
        row.addWidget(self.breakdown_tabs, 1)
        return row

    def _build_bottom(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(SPACE[4])

        self.recent_card = SectionCard("Últimas ventas", "Tickets originales del período", "ticket")
        self.tbl_recent = StyledTable(
            ["CUÁNDO", "TICKET", "ARTÍCULOS", "PAGO", "CAJERO", "TOTAL"],
            stretch_column=0,
            numeric_columns=(2, 5),
        )
        self.tbl_recent.setMinimumHeight(110)
        # La insignia de pago no cuenta para "ajustar al contenido": sin ancho
        # fijo, la columna medía 27 px y se leía "Efe…".
        self.tbl_recent.fix_column_width(3, 150)
        self.tbl_recent.fix_column_width(1, 90)
        self.tbl_recent.fix_column_width(5, 110)
        self.tbl_recent.set_touch_mode(True)
        self.recent_card.content_layout().addWidget(self.tbl_recent)
        self.empty_recent = EmptyState("ticket", "Todavía no hay ventas", "Cobra la primera desde el Punto de Venta.")
        self.recent_card.content_layout().addWidget(self.empty_recent)
        row.addWidget(self.recent_card, 5)

        row.addWidget(self._build_quick_actions(), 3)
        return row

    def _build_quick_actions(self) -> Card:
        """Accesos directos a lo que más se hace. Botones grandes (Fitts)."""
        card = SectionCard("Accesos rápidos", "Operaciones frecuentes", "flecha_arriba_derecha")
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
            button.setMinimumHeight(44)
            button.clicked.connect(lambda _c=False, t=target: self.navigate_requested.emit(t))
            grid.addWidget(button, position // 2, position % 2)
            self._quick_buttons.append((button, permission))

        card.content_layout().addLayout(grid)
        card.content_layout().addStretch()
        return card

    # ── Ciclo de vida ────────────────────────────────────────────────────

    #: Aunque no cambie nada, la tendencia "contra la misma hora de ayer" se mueve con el reloj: se renueva al menos cada tanto.
    MAX_AGE_SECONDS = 300

    def on_enter(self) -> None:
        self._timer.setInterval(get_settings().dashboard_refresh_seconds * 1000)
        if self._is_stale():
            self.request_refresh(silent=self._data is not None)  # ya hay cifras a la vista: se renuevan sin tapar la pantalla
        self._timer.start()

    def _is_stale(self) -> bool:
        """¿Hace falta volver a calcular? No si nada cambió, es el mismo período y las cifras son recientes."""
        import time

        return (
            self._data is None
            or self._drawn_with != self._key_now()
            or time.monotonic() - self._drawn_at > self.MAX_AGE_SECONDS
        )

    def _key_now(self) -> tuple:
        return (*self._data_key(), self._period)

    def _auto_refresh(self) -> None:
        """Temporizador: solo recarga si de verdad hay algo nuevo, y sin ocultar las cifras que ya se ven."""
        if self._is_stale() and not self._queries.busy:
            self.request_refresh(silent=True)

    def on_leave(self) -> None:
        self._timer.stop()
        self._pdf_export.cancel()
        self._queries.cancel()

    def _save_pdf(self) -> None:
        if self._data is not None:
            self._pdf_export.save(self._data.window)

    def notify_changed(self) -> None:
        """Otra pantalla cambió los números (una venta, un abono).

        Si el dashboard está a la vista se recarga; si no, se deja para cuando
        se entre. Recargar algo que nadie está viendo es consultar la base de
        gratis.
        """
        if self.isVisible():
            self.request_refresh()

    def _on_period(self, period: str) -> None:
        self._period = period
        self.request_refresh()

    def _apply_data(self, data):
        self.data_state.prepare_content()
        self._render_header(data)
        self._render_kpis(data)
        self._render_chart(data)
        self._render_alerts(data)
        self._render_top(data)
        self._render_shares(data)
        self._render_recent(data)
        self._render_quick_actions()
        self._update_recent_columns()
        self.data_state.show_content(empty=data.is_empty)

    def request_refresh(self, silent: bool = False):
        """Pide las cifras. `silent=True` deja a la vista las que ya hay (una recarga automática no debe tapar la pantalla)."""
        self._requested_key = self._key_now()
        if not silent:
            self._data = None
            self.btn_pdf.setEnabled(False)
            self.data_state.show_loading(f"Preparando el resumen: {self._period_label()}")
        self._queries.request(partial(dashboard_service.load, self._period))

    def _period_label(self) -> str:
        from zyra.core.periods import PERIOD_LABELS

        return PERIOD_LABELS.get(self._period, "").lower()

    def _receive_data(self, data):
        try:
            self._data = data
            self._apply_data(data)
            import time

            self._drawn_with = getattr(self, "_requested_key", self._key_now())
            self._drawn_at = time.monotonic()
            self.btn_pdf.setVisible(auth_service.can("ver_reportes"))
            self.btn_pdf.setEnabled(auth_service.can("ver_reportes"))
        except Exception:
            logger.exception("Error dibujando análisis")
            self._query_failed(False)

    def _query_failed(self, denied):
        self._data = None
        self.btn_pdf.setEnabled(False)
        self.data_state.show_error(denied=denied)

    def refresh(self) -> None:
        if self._refreshing:
            return
        self._queries.cancel()
        self._refreshing = True
        self.segmented.setEnabled(False)
        self.data_state.show_loading()
        try:
            self._data = dashboard_service.load(self._period)
            data = self._data
            self._apply_data(data)
        except auth_service.PermissionDenied:
            self._data = None
            self.data_state.show_error(denied=True)
        except Exception:
            logger.exception("Error cargando el dashboard")
            self._data = None
            self.data_state.show_error()
        finally:
            self.segmented.setEnabled(True)
            self._refreshing = False
            self.btn_pdf.setVisible(auth_service.can("ver_reportes"))
            self.btn_pdf.setEnabled(self._data is not None)

    # ── Pintado ──────────────────────────────────────────────────────────

    def _render_header(self, data: DashboardData) -> None:
        session = auth_service.current()
        nombre = session.name.split()[0].title() if session else ""
        self.lbl_greeting.setText(f"{greeting_for()}, {nombre}" if nombre else greeting_for())
        self.lbl_date.setText(("DEMO · " if demo_mode() else "") +
                              fmt_date_long().capitalize())

        abierta = data.register_open
        self.badge_register.setText("● Caja abierta" if abierta else "● Caja cerrada")
        self.badge_register.setProperty("badge", "success" if abierta else "danger")
        from zyra.ui.stylesheet import repolish

        repolish(self.badge_register)

    def _render_kpis(self, data: DashboardData) -> None:
        clear_layout(self.kpi_grid)
        comparacion = data.window.comparison_label
        period = metric_period(data.window)
        context = lambda definition: metric_description(data.window, definition)  # noqa: E731

        cards = [
            KPICard(
                "Ventas netas",
                fmt_money(data.revenue.value),
                "cobrar",
                trend=data.revenue.change_pct,
                subtitle=comparacion if data.revenue.change_pct is not None else _sin_comparacion(data),
                hero=True,
                period=period,
                description=context("Ventas registradas menos devoluciones del período, en pesos mexicanos (MXN). Incluye fiados; no es efectivo de caja."),
            ),
            KPICard(
                "Tickets",
                fmt_qty(data.tickets.value),
                "ticket",
                trend=data.tickets.change_pct,
                subtitle="ventas registradas" + ("" if data.tickets.change_pct is not None else " · " + _sin_comparacion(data)),
                period=period,
                description=context("Número de tickets registrados en el período. Una devolución no borra el ticket original."),
            ),
            KPICard(
                "Ticket promedio",
                fmt_money(data.avg_ticket.value),
                "billetera",
                trend=data.avg_ticket.change_pct,
                subtitle="ventas netas entre número de tickets",
                period=period,
                description=context("Ingresos netos divididos entre tickets del período, en pesos mexicanos (MXN). Sin tickets se muestra cero."),
            ),
        ]
        if data.profit is not None:
            cards.append(
                KPICard(
                    "Utilidad estimada",
                    fmt_money(data.profit.value),
                    "sube",
                    tone="danger" if data.profit.value < 0 else "success",
                    trend=data.profit.change_pct,
                    subtitle=f"margen {fmt_percent(data.margin_pct)}" if data.margin_pct is not None else "sin costos registrados para calcular el margen",
                    period=period,
                    description=context("Ingresos netos menos costo histórico vendido, más costo histórico devuelto, en pesos mexicanos (MXN). No descuenta gastos ni equivale a caja."),
                )
            )

        # Por el ancho real del contenido, no el de la ventana: la barra
        # lateral se come ~230 px y con el breakpoint de ventana salían 2
        # columnas donde caben 4.
        columns = 4 if self.width() >= 800 else 2
        for column in range(self.kpi_grid.columnCount()):
            self.kpi_grid.setColumnStretch(column, 0)
        for index, card in enumerate(cards):
            self.kpi_grid.addWidget(card, index // columns, index % columns)
        for column in range(columns):
            self.kpi_grid.setColumnStretch(column, 1)

    def _render_chart(self, data: DashboardData) -> None:
        if self.chart_card.title_label is not None:
            self.chart_card.title_label.setText(SERIES_TITLES.get(data.window.key, "Ventas"))

        self.lbl_busiest.setText(f"Hora pico: {data.busiest_hour}" if data.busiest_hour else "")
        signature = tuple((p.label, p.value, p.is_current) for p in data.series)
        if getattr(self, "_chart_signature", None) == signature:
            return
        draw_bars(
            self.canvas,
            [p.label for p in data.series],
            [p.value for p in data.series],
            [p.is_current for p in data.series],
        )

        self._chart_signature = signature

    def _render_alerts(self, data: DashboardData) -> None:
        alerts = list(data.alerts)
        if data.register_open:
            alerts.append(dashboard_service.Alert("caja_abierta", "bueno", "Caja abierta",
                                                 "Se puede cobrar en el turno actual.", "Caja", "Ver caja"))
        elif not alerts:
            alerts.append(dashboard_service.Alert("sin_alertas", "bueno", "Sin pendientes detectados",
                                                 "Los controles revisados no muestran alertas."))
        self.alert_list.set_alerts(alerts)

    def _render_top(self, data: DashboardData) -> None:
        productos = data.top_products
        selected_id = self.cmb_product.currentData()
        selected_row = self.tbl_top.currentRow()
        selected_item = self.tbl_top.item(selected_row, 0)
        selected_table_id = selected_item.data(Qt.UserRole) if selected_item else None
        scroll = self.tbl_top.verticalScrollBar().value()
        self.tbl_top.setColumnHidden(3, data.profit is None)
        self.lbl_product_period.setText(
            f"{data.window.label}: {data.window.start:%d/%m/%Y %H:%M} — {data.window.end:%d/%m/%Y %H:%M} · "
            f"Stock consultado: {data.stock_as_of:%d/%m/%Y %H:%M}" if data.stock_as_of else data.window.label)
        self.tbl_top.setVisible(bool(productos))
        self.empty_top.setVisible(not productos)
        self.tbl_top.setRowCount(len(productos))
        for row, producto in enumerate(productos):
            nombre = cell(producto.name, bold=row == 0)
            nombre.setData(Qt.UserRole, producto.product_id)
            nombre.setToolTip(producto.name + (" · Inactivo" if not producto.active else ""))
            self.tbl_top.setItem(row, 0, nombre)
            unit = "pzas" if producto.unit == "PIEZA" else "granel"
            self.tbl_top.setItem(row, 1, cell(f"{fmt_qty(producto.units)} {unit}", align=ALIGN_RIGHT))
            revenue = money_cell(producto.revenue, bold=True)
            if producto.profit is not None:
                revenue.setToolTip(f"Utilidad: {fmt_money(producto.profit)}")
            self.tbl_top.setItem(row, 2, revenue)
            self.tbl_top.setItem(row, 3, money_cell(producto.profit) if producto.profit is not None else cell(""))
            self.tbl_top.setItem(row, 4, cell(f"{fmt_qty(producto.stock)} {unit}", align=ALIGN_RIGHT))
            if producto.product_id == selected_table_id:
                self.tbl_top.setCurrentCell(row, 0)
        self.tbl_top.verticalScrollBar().setValue(scroll)
        self.cmb_product.blockSignals(True)
        self.cmb_product.clear()
        for producto in productos:
            self.cmb_product.addItem(producto.name, producto.product_id)
        index = self.cmb_product.findData(selected_id)
        self.cmb_product.setCurrentIndex(max(0, index) if productos else -1)
        self.cmb_product.blockSignals(False)
        self.cmb_product.setEnabled(bool(productos))
        self._render_product_evolution()
        units = {}
        for producto in productos:
            units[producto.unit] = units.get(producto.unit, 0) + producto.units
        quantities = " · ".join(f"{fmt_qty(value)} {'pzas' if unit == 'PIEZA' else 'granel'}" for unit, value in sorted(units.items()))
        text = f"Ranking: {len(productos)} productos · {quantities} · ingresos {fmt_money(sum(p.revenue for p in productos))}"
        if data.profit is not None:
            text += f" · utilidad estimada {fmt_money(sum(p.profit or 0 for p in productos))}"
        self.lbl_product_totals.setText(text + ". Subconjunto del período; stock actual, no histórico.")
        self.lbl_product_totals.setVisible(bool(productos))

    def _render_product_evolution(self, *_args) -> None:
        selected_id = self.cmb_product.currentData()
        products = self._data.top_products if self._data else []
        product = next((p for p in products if p.product_id == selected_id), None)
        self.cmb_product.setToolTip(product.name if product else "Sin productos")
        points = product.evolution if product else []
        draw_bars(self.product_canvas, [p.label for p in points],
                  [p.value for p in points], [p.is_current for p in points])

    def _render_shares(self, data: DashboardData) -> None:
        self.category_donut.set_categories(data.categories)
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

    def _update_recent_columns(self) -> None:
        for column in (2, 4):
            self.tbl_recent.setColumnHidden(column, self.width() < 1250)

    def on_breakpoint_changed(self, breakpoint: Breakpoint, previous: Breakpoint | None) -> None:
        padding = breakpoint.content_padding
        self._root.setContentsMargins(padding, SPACE[4], padding, padding)

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        if hasattr(self, "tbl_recent"):
            self._update_recent_columns()
        # Las columnas de KPIs dependen del ancho del contenido: se recalculan
        # sólo cuando cruzan el umbral, no en cada píxel.
        columns = 4 if self.width() >= 800 else 2
        if self._data is not None and columns != getattr(self, "_kpi_columns", None):
            self._kpi_columns = columns
            self._render_kpis(self._data)



def _page(layout) -> QWidget:
    """Envuelve un layout para poder meterlo como pestaña."""
    page = QWidget()
    wrapper = QVBoxLayout(page)
    wrapper.setContentsMargins(0, SPACE[3], 0, 0)
    wrapper.addLayout(layout)
    return page


def _sin_comparacion(data) -> str:
    """Por qué no hay porcentaje de crecimiento, dicho para quien no sabe de bases de datos."""
    if not data.comparable:
        return "sin registro completo del período anterior"
    return "sin ventas en el período anterior"
