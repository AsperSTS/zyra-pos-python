"""Punto de venta: cuatro carritos, lector de barras y alta rápida."""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QMenu,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.shortcuts import (
    ACTION_CALCULATOR,
    ACTION_CANCEL_SALE,
    ACTION_CASH_CUT,
    ACTION_CASH_IN,
    ACTION_CASH_OUT,
    ACTION_CHECKOUT,
    ACTION_CLEAR_SEARCH,
    ACTION_COMMON_PRODUCT,
    ACTION_FREE_TICKET,
    ACTION_HELP,
    ACTION_NEXT_TICKET,
    ACTION_QUANTITY,
    ACTION_SALES_TODAY,
    ACTION_SEARCH_PRODUCT,
    BY_ACTION,
    CART_KEYS,
    EXTRA_SHORTCUTS,
    NAV_SHORTCUTS,
    SHORTCUTS,
    allowed_shortcuts,
    key_for,
)
from zyra.config.theme import (
    ACCENT_500,
    DANGER,
    SPACE,
    Breakpoint,
)
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.data.models.cash import CASH_IN, CASH_OUT
from zyra.services import auth_service, catalog_service, sales_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.cash_service import CashError
from zyra.services.catalog_service import ProductRow
from zyra.services.sales_service import Cart, SaleError
from zyra.ui.dialogs import DiscountDialog, PaymentDialog, ProductPickerDialog, QuickProductDialog
from zyra.ui.helpers import (
    ALIGN_CENTER,
    ALIGN_RIGHT,
    cell,
    centered,
    confirm,
    error,
    inform,
    label,
    money_cell,
    warn,
)
from zyra.ui.icons import icon as make_icon
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    BigActionButton,
    Card,
    GhostButton,
    IconButton,
    ScanLineEdit,
    SecondaryButton,
    ShortcutBar,
    StyledTable,
    TableWithEmptyState,
    icon_label,
)

#: Cuatro clientes a la vez: es lo que un mostrador chico llega a manejar sin
#: que el cajero se pierda de qué ticket es de quién.
CART_COUNT = 4

COL_DELETE = 0
COL_CODE = 1
COL_NAME = 2
COL_PRICE = 3
COL_QTY = 4
COL_SUBTOTAL = 5


class SaleTab(QWidget):
    """Un ticket: buscador, carrito y cobro."""

    sale_completed = Signal()
    cart_changed = Signal(bool)  # True si tiene artículos

    def __init__(self, number: int, parent=None):
        super().__init__(parent)
        self.number = number
        self.cart = Cart()
        self._suggestions: list[ProductRow] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(lambda: self._live_search(self.txt_scan.text()))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, SPACE[3], 0, 0)
        layout.setSpacing(SPACE[3])

        layout.addWidget(self._build_scan_bar())

        # Splitter: el cajero decide cuánto espacio quiere para sugerencias.
        splitter = QSplitter(Qt.Vertical)
        splitter.setChildrenCollapsible(True)
        splitter.addWidget(self._build_suggestions())
        splitter.addWidget(self._build_cart())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([0, 600])
        self._splitter = splitter
        layout.addWidget(splitter, 1)

        layout.addWidget(self._build_footer())
        self._refresh_cart()

    # ── Construcción ─────────────────────────────────────────────────────

    def _build_scan_bar(self) -> Card:
        card = Card(elevated=False)
        row = QHBoxLayout(card)
        row.setContentsMargins(SPACE[3], SPACE[2], SPACE[3], SPACE[2])
        row.setSpacing(SPACE[2])

        icon = icon_label("buscar", 22, "#676B78")

        self.txt_scan = ScanLineEdit(
            "Escanee el código o escriba el nombre — Enter para agregar"
        )
        self.txt_scan.scanned.connect(self._on_scanned)
        self.txt_scan.submitted.connect(self._on_typed)
        self.txt_scan.textChanged.connect(self._schedule_search)
        # ↑ ↓ mueven la selección de sugerencias sin sacar el foco del
        # buscador: el cajero no suelta el teclado para elegir.
        self.txt_scan.installEventFilter(self)

        self.btn_quick = SecondaryButton("Producto común", "producto_comun")
        self.btn_quick.setToolTip(
            f"Dar de alta algo que no está en el sistema ({key_for(ACTION_COMMON_PRODUCT)})"
        )
        # Con lambda: `clicked` manda `checked=False` y, conectado directo,
        # llegaba como `initial_name` y el diálogo tronaba con `False.upper()`.
        self.btn_quick.clicked.connect(lambda _checked=False: self._quick_create())

        # Vive aquí y no en el pie: el pie ya está lleno a 543 px de alto, y esta barra tiene el buscador que se estira.
        self.btn_discount = IconButton("descuento", "Descuento (% o $) al renglón seleccionado o a toda la cuenta", "secondary")
        menu = QMenu(self.btn_discount)
        menu.addAction("Al renglón seleccionado", self._discount_line)
        menu.addAction("A toda la cuenta", self._discount_cart)
        self.btn_discount.setMenu(menu)

        row.addWidget(icon)
        row.addWidget(self.txt_scan, 1)
        row.addWidget(self.btn_discount)
        row.addWidget(self.btn_quick)
        return card

    def _build_suggestions(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tbl_suggestions = StyledTable(
            ["CÓDIGO", "PRODUCTO", "EXIST.", "PRECIO"],
            stretch_column=1,
            numeric_columns=(2, 3),
        )
        self.tbl_suggestions.setMaximumHeight(190)
        self.tbl_suggestions.doubleClicked.connect(self._pick_suggestion)
        # Enter sobre la lista también agrega: el cajero no debe soltar el teclado.
        for key in (Qt.Key_Return, Qt.Key_Enter):
            shortcut = QShortcut(QKeySequence(key), self.tbl_suggestions, self._pick_current)
            shortcut.setContext(Qt.WidgetShortcut)
        layout.addWidget(self.tbl_suggestions)

        container.setVisible(False)
        self._suggestions_box = container
        return container

    def _build_cart(self) -> Card:
        """El carrito va sobre una superficie blanca, no sobre el fondo gris:
        es la zona donde el cajero mira todo el día."""
        self.tbl_cart = TableWithEmptyState(
            ["", "CÓDIGO", "PRODUCTO", "PRECIO", "CANT", "SUBTOTAL"],
            empty_icon="carrito_vacio",
            empty_title="Carrito vacío",
            empty_hint="Escanee un producto o escriba su nombre para empezar.",
            stretch_column=COL_NAME,
            numeric_columns=(COL_PRICE, COL_QTY, COL_SUBTOTAL),
        )
        self.tbl_cart.table.fix_column_width(COL_DELETE, 64)
        # Renglones de 48 px: en caja se pica con el dedo o con prisa.
        self.tbl_cart.table.set_touch_mode(True)
        self.tbl_cart.table.cellDoubleClicked.connect(self._edit_quantity)

        card = Card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(SPACE[1], SPACE[1], SPACE[1], SPACE[1])
        layout.addWidget(self.tbl_cart)
        return card

    def _build_footer(self) -> Card:
        card = Card()
        row = QHBoxLayout(card)
        row.setContentsMargins(SPACE[5], SPACE[3], SPACE[5], SPACE[3])
        row.setSpacing(SPACE[3])

        btn_clear = GhostButton("Vaciar ticket", "borrar")
        btn_clear.setToolTip(f"Quitar todo del ticket ({key_for(ACTION_CANCEL_SALE)})")
        btn_clear.clicked.connect(self._clear_cart)
        btn_remove = GhostButton("Quitar renglón", "quitar")
        btn_remove.setToolTip("Quitar el renglón seleccionado (Supr con el buscador vacío)")
        btn_remove.clicked.connect(self._remove_selected)

        self.lbl_items = label("0 artículos", role="caption")
        self.lbl_discount = label("", role="caption")
        self.lbl_discount.setVisible(False)

        totals = QVBoxLayout()
        totals.setSpacing(0)
        totals.addWidget(label("TOTAL", role="overline"))
        totals.addWidget(self.lbl_discount)
        self.lbl_total = label(fmt_money(0), role="total")
        totals.addWidget(self.lbl_total)

        self.btn_pay = BigActionButton("COBRAR", key_for(ACTION_CHECKOUT))
        self.btn_pay.clicked.connect(self.checkout)

        row.addWidget(btn_clear)
        row.addWidget(btn_remove)
        row.addStretch()
        row.addWidget(self.lbl_items)
        row.addSpacing(SPACE[5])
        row.addLayout(totals)
        row.addSpacing(SPACE[5])
        row.addWidget(self.btn_pay)
        return card

    # ── Entrada ──────────────────────────────────────────────────────────

    def eventFilter(self, watched, event):  # noqa: N802 - API de Qt
        if watched is not self.txt_scan or event.type() != QEvent.KeyPress:
            return super().eventFilter(watched, event)
        key = event.key()
        if key in (Qt.Key_Up, Qt.Key_Down) and self._suggestions_box.isVisible() and self._suggestions:
            self._move_suggestion(-1 if key == Qt.Key_Up else 1)
            return True
        # Como en Eleventa: con el buscador vacío, + y − cambian la cantidad y
        # Supr quita el renglón. Con texto escrito, las teclas escriben/borran.
        if not self.txt_scan.text() and not self.cart.is_empty():
            if key == Qt.Key_Plus:
                self._step_quantity(1)
                return True
            if key == Qt.Key_Minus:
                self._step_quantity(-1)
                return True
            if key == Qt.Key_Delete:
                self._delete_row(self._current_row())
                return True
        return super().eventFilter(watched, event)

    def _current_row(self) -> int:
        """El renglón seleccionado, o el último agregado si no hay selección."""
        row = self.tbl_cart.selected_row()
        return row if row is not None and row < len(self.cart.lines) else len(self.cart.lines) - 1

    def _step_quantity(self, step: int) -> None:
        row = self._current_row()
        line = self.cart.lines[row]
        quantity = line.quantity + step
        if quantity <= 0:
            self._delete_row(row)
            return
        self.cart.set_quantity(row, quantity)
        self._refresh_cart()
        self.tbl_cart.table.selectRow(row)

    def edit_current_quantity(self) -> None:
        """Ins: pedir la cantidad del renglón actual (el "Varios" de Eleventa)."""
        if not self.cart.is_empty():
            self._edit_quantity(self._current_row(), COL_QTY)

    def _move_suggestion(self, step: int) -> None:
        current = self.tbl_suggestions.selected_row() or 0
        row = max(0, min(len(self._suggestions) - 1, current + step))
        self.tbl_suggestions.selectRow(row)
        self.tbl_suggestions.scrollToItem(self.tbl_suggestions.item(row, 0))

    def _on_scanned(self, code: str) -> None:
        """Vino de un lector: al carrito sin preguntar."""
        self._search_timer.stop()
        matches = catalog_service.matches_by_code(code)
        if len(matches) > 1:
            product = self._choose_among(code, matches)
            if product is None:
                self.txt_scan.reset()
                return
            self._add(product)
            return
        product = matches[0] if matches else None
        if product is None and not code.isdecimal():
            # Un nombre conocido tecleado rápido también puede parecer lector.
            named = catalog_service.find_for_sale(code)
            if named is not None and named.name == code.upper():
                product = named
        if product is None:
            # Un código escaneado que no existe es mercancía nueva: ofrecer
            # darla de alta ahí mismo en vez de dejar al cajero atorado.
            self._offer_register_unknown(code)
            return
        self._add(product)

    def _on_typed(self, term: str) -> None:
        """Se tecleó y se dio Enter."""
        pending = self._search_timer.isActive()
        self._search_timer.stop()
        matches = catalog_service.matches_by_code(term)
        if len(matches) > 1:
            chosen = self._choose_among(term, matches)
            if chosen is not None:
                self._add(chosen)
            self.txt_scan.reset()
            return
        if matches:
            self._add(matches[0])
            return
        if pending:
            self._live_search(term)
        if self._suggestions:
            self._pick_current()
            return
        product = catalog_service.find_for_sale(term)
        if product is None:
            self._offer_register_unknown(term, is_code=term.isdecimal())
            return
        self._add(product)

    def _choose_among(self, code: str, matches) -> ProductRow | None:
        """Varios productos con el mismo código: el cajero elige cuál se vende."""
        dialog = ProductPickerDialog(code, matches, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.chosen

    def _offer_register_unknown(self, term: str, is_code: bool = True) -> None:
        message = (
            f'El código {term} no está registrado.\n\n¿Lo damos de alta ahora?'
            if is_code
            else f'No encontré "{term}".\n\n¿Lo damos de alta ahora?'
        )
        if not confirm(self, "Producto no registrado", message):
            self.txt_scan.reset()
            return
        if is_code:
            self._quick_create(barcode=term)
        else:
            self._quick_create(initial_name=term)

    def _schedule_search(self, text: str) -> None:
        """Espera una pausa al teclear; un escaneo no consulta cada prefijo."""
        self._search_timer.stop()
        self._suggestions = []
        self._suggestions_box.setVisible(False)
        self._splitter.setSizes([0, 600])
        if len(text.strip()) >= 2:
            self._search_timer.start()

    def _live_search(self, text: str) -> None:
        self._suggestions = catalog_service.search_products(text.strip())
        if not self._suggestions:
            self._suggestions_box.setVisible(False)
            self._splitter.setSizes([0, 600])
            return

        self.tbl_suggestions.setRowCount(len(self._suggestions))
        for row, product in enumerate(self._suggestions):
            out = product.stock <= 0
            self.tbl_suggestions.setItem(row, 0, cell(product.display_code))
            self.tbl_suggestions.setItem(row, 1, cell(product.name))
            self.tbl_suggestions.setItem(
                row,
                2,
                cell(
                    "AGOTADO" if out else fmt_qty(product.stock),
                    color=DANGER if out else None,
                    align=ALIGN_RIGHT,
                ),
            )
            self.tbl_suggestions.setItem(row, 3, money_cell(product.sale_price))
        self.tbl_suggestions.selectRow(0)
        self._suggestions_box.setVisible(True)
        self._splitter.setSizes([190, 450])

    def _pick_suggestion(self, index) -> None:
        self._add(self._suggestions[index.row()])

    def _pick_current(self) -> None:
        row = self.tbl_suggestions.selected_row() or 0
        if 0 <= row < len(self._suggestions):
            self._add(self._suggestions[row])

    def _quick_create(self, initial_name: str = "", barcode: str = "") -> None:
        try:
            auth_service.require("alta_rapida_producto")
            dialog = QuickProductDialog(initial_name=initial_name, barcode=barcode, parent=self)
            if dialog.exec() != QDialog.DialogCode.Accepted or dialog.created is None:
                self.txt_scan.reset()
                return
        except PermissionDenied as exc:
            warn(self, "Sin permiso", str(exc))
            return
        finally:
            self.focus_input()
        # Si el producto común se capturó a granel con menos de una unidad,
        # añadir 1 vendería más de lo que se acaba de registrar.
        self._add(dialog.created, quantity=min(1.0, dialog.created.stock))

    # ── Carrito ──────────────────────────────────────────────────────────

    def _add(self, product: ProductRow, quantity: float = 1.0) -> None:
        if product.stock <= 0:
            if not confirm(
                self,
                "Sin existencia",
                f"{product.name} aparece agotado en el sistema.\n\n"
                "¿Desea venderlo de todos modos?",
            ):
                self.txt_scan.reset()
                return
        self.cart.add(product, quantity)
        self._suggestions_box.setVisible(False)
        self._splitter.setSizes([0, 600])
        self.txt_scan.reset()
        self._refresh_cart()
        self.focus_input()

    def _edit_quantity(self, row: int, column: int) -> None:
        if column != COL_QTY or row >= len(self.cart.lines):
            return
        line = self.cart.lines[row]
        quantity, accepted = QInputDialog.getDouble(
            self, "Cantidad", f"¿Cuántos {line.name}?", line.quantity, 0.001, 9999, 3
        )
        if accepted:
            self.cart.set_quantity(row, quantity)
            self._refresh_cart()
        self.focus_input()

    def _discount_line(self) -> None:
        row = self.tbl_cart.selected_row()
        if row is None or row >= len(self.cart.lines):
            inform(self, "Descuento", "Seleccione primero el renglón al que se aplicará el descuento.")
            self.focus_input()
            return
        line = self.cart.lines[row]
        dialog = DiscountDialog(f"Descuento — {line.name}", line.gross, line.discount, self)
        if dialog.exec():
            self.cart.set_line_discount(row, None if dialog.removed else dialog.discount)
            self._refresh_cart()
        self.focus_input()

    def _discount_cart(self) -> None:
        if self.cart.is_empty():
            return
        dialog = DiscountDialog("Descuento a la cuenta", self.cart.subtotal, self.cart.discount, self)
        if dialog.exec():
            self.cart.set_discount(None if dialog.removed else dialog.discount)
            self._refresh_cart()
        self.focus_input()

    def _remove_selected(self) -> None:
        row = self.tbl_cart.selected_row()
        if row is not None:
            self.cart.remove(row)
            self._refresh_cart()
        self.focus_input()

    def _clear_cart(self) -> None:
        if self.cart.is_empty():
            return
        if confirm(self, "Limpiar carrito", "¿Vaciar este ticket?", dangerous=True):
            self.cart.clear()
            self._refresh_cart()
        self.focus_input()

    def _refresh_cart(self) -> None:
        lines = self.cart.lines
        self.tbl_cart.set_row_count(len(lines))
        for row, line in enumerate(lines):
            button = IconButton("cerrar", f"Quitar {line.name}", variant="danger-soft", size=32)
            button.setIcon(make_icon("cerrar", DANGER))
            button.clicked.connect(
                lambda _checked=False, index=row: self._delete_row(index)
            )
            self.tbl_cart.setCellWidget(row, COL_DELETE, centered(button))

            self.tbl_cart.setItem(row, COL_CODE, cell(line.barcode))
            self.tbl_cart.setItem(
                row, COL_NAME,
                cell(f"{line.name}  (−{line.discount.label})" if line.discount else line.name),
            )
            self.tbl_cart.setItem(row, COL_PRICE, money_cell(line.price))
            self.tbl_cart.setItem(
                row,
                COL_QTY,
                cell(f"{line.quantity:g}", bold=True, align=ALIGN_CENTER,
                     tooltip="Doble clic para cambiar la cantidad"),
            )
            self.tbl_cart.setItem(
                row, COL_SUBTOTAL, money_cell(line.subtotal, bold=True)
            )

        count = self.cart.item_count
        self.lbl_items.setText(f"{fmt_qty(count)} artículo{'s' if count != 1 else ''}")
        self.lbl_total.setText(fmt_money(self.cart.total))
        saved = self.cart.total_discount
        self.lbl_discount.setVisible(saved > 0)
        self.lbl_discount.setText(f"Descuento −{fmt_money(saved)}")
        self.btn_pay.setEnabled(not self.cart.is_empty())
        self.cart_changed.emit(not self.cart.is_empty())

    def _delete_row(self, row: int) -> None:
        self.cart.remove(row)
        self._refresh_cart()

    # ── Cobro ────────────────────────────────────────────────────────────

    def checkout(self) -> None:
        try:
            auth_service.require("vender")
            self._checkout()
        except PermissionDenied as exc:
            warn(self, "Sin permiso", str(exc))
        finally:
            self.focus_input()

    def _checkout(self) -> None:
        if self.cart.is_empty():
            inform(self, "Carrito vacío", "Agregue artículos antes de cobrar.")
            return

        dialog = PaymentDialog(self.cart.total, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        method, paid, customer = dialog.get_values()

        for attempt in range(2):
            try:
                result = sales_service.checkout(
                    self.cart, method, paid, customer, register=self.number
                )
                break
            except CashError as exc:
                if attempt:
                    warn(self, "No se pudo cobrar", str(exc))
                    return
                # Abrir caja y reintentar con el mismo método, monto y cliente.
                if not confirm(self, "La caja está cerrada", f"{exc}\n\n¿Abrirla ahora?"):
                    return
                opener = getattr(self.window(), "cash", None)
                if opener is None or not opener.open_register():
                    return
            except (SaleError, PermissionDenied) as exc:
                warn(self, "No se pudo cobrar", str(exc))
                return
            except Exception as exc:
                logger.exception("Error registrando la venta")
                error(self, "Error", str(exc))
                return

        if result.method == "fiado":
            title = "Fiado registrado"
            message = f"Cliente: {customer}\nDeuda nueva: {fmt_money(result.total)}"
        else:
            title = "Cobro exitoso"
            message = f"Total: {fmt_money(result.total)}\n"
        if result.method == "efectivo":
            message += (
                f"Pagó: {fmt_money(result.paid)}\n"
                f"CAMBIO: {fmt_money(result.change)}"
            )
        inform(self, title, message)

        self.cart.clear()
        self._refresh_cart()
        self.txt_scan.reset()
        self.sale_completed.emit()

    def focus_input(self) -> None:
        self.txt_scan.setFocus()

    def clear_search(self) -> None:
        """Esc: borra lo escrito y esconde las sugerencias."""
        self.txt_scan.reset()
        self._suggestions = []
        self._suggestions_box.setVisible(False)
        self._splitter.setSizes([0, 600])
        self.txt_scan.setFocus()


class POSView(BaseView):
    """Contenedor de los cuatro tickets."""

    title = None
    required_permission = "vender"

    def __init__(self, on_sale_done=None, on_register_needed=None, parent=None):
        super().__init__(parent)
        self.on_sale_done = on_sale_done
        # Lo llama el POS cuando hay que cobrar y no hay caja abierta.
        self.on_register_needed = on_register_needed

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[4], SPACE[3], SPACE[4], SPACE[4])
        layout.setSpacing(0)

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.North)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.sale_tabs: list[SaleTab] = []
        self._busy = [False] * CART_COUNT
        for number in range(1, CART_COUNT + 1):
            tab = SaleTab(number)
            if on_sale_done is not None:
                tab.sale_completed.connect(on_sale_done)
            tab.sale_completed.connect(lambda i=number - 1: self._mark_busy(i, False))
            tab.cart_changed.connect(
                lambda busy, i=number - 1: self._mark_busy(i, busy)
            )
            self.sale_tabs.append(tab)
            self.tabs.addTab(tab, f"Cliente {number}")

        layout.addWidget(self.tabs)

        layout.addWidget(self._build_shortcut_bar())
        self._install_shortcuts()

    def _build_shortcut_bar(self) -> ShortcutBar:
        bar = ShortcutBar()
        bar.activated.connect(self._run_action)
        self.shortcut_bar = bar
        return bar

    def _install_shortcuts(self) -> None:
        """Cablea las teclas contra el mapa de `config/shortcuts.py`.

        Ni una tecla escrita a mano aquí: cambiar F7 por F8 es tocar el mapa,
        no buscar literales por las vistas.
        """
        for shortcut in SHORTCUTS + EXTRA_SHORTCUTS:
            QShortcut(
                QKeySequence(shortcut.key),
                self,
                lambda action=shortcut.action: self._run_action(action),
            )

    def _run_action(self, action: str) -> None:
        """Ejecuta la acción de un atajo, si el rol la tiene permitida."""
        if not auth_service.can("vender"):
            warn(self, "Sin permiso", "Inicia sesión para usar el punto de venta.")
            return
        shortcut = BY_ACTION.get(action)
        if shortcut and shortcut.permission and not auth_service.can(shortcut.permission):
            warn(
                self,
                "Sin permiso",
                f"Su rol no puede usar {shortcut.key} ({shortcut.label}).",
            )
            return

        handler = self._handlers().get(action)
        if handler is None:
            # Un atajo declarado sin implementación todavía. Se avisa en vez de
            # no hacer nada, que se leería como que la tecla está rota.
            logger.debug(f"Atajo sin implementar: {action}")
            inform(
                self,
                "Todavía no disponible",
                f"{shortcut.label if shortcut else action} aún no está disponible.",
            )
            return
        handler()

    def _handlers(self) -> dict:
        """Acción → qué hacer. Lo que aún no existe simplemente no está aquí."""
        handlers = {
            ACTION_CHECKOUT: self._checkout_current,
            ACTION_COMMON_PRODUCT: self._quick_create_current,
            ACTION_SEARCH_PRODUCT: self._focus_search,
            ACTION_CANCEL_SALE: self._cancel_current,
            ACTION_HELP: self._show_help,
            ACTION_CASH_CUT: lambda: self._cash_action("close_register"),
            ACTION_CASH_OUT: lambda: self._cash_action("register_movement", CASH_OUT),
            ACTION_CASH_IN: lambda: self._cash_action("register_movement", CASH_IN),
            ACTION_SALES_TODAY: self._show_day_sales,
            ACTION_CALCULATOR: self._show_calculator,
            ACTION_CLEAR_SEARCH: self._clear_search,
            ACTION_QUANTITY: lambda: self._current() and self._current().edit_current_quantity(),
            ACTION_NEXT_TICKET: self._next_ticket,
            ACTION_FREE_TICKET: self._free_ticket,
        }
        for index in range(CART_COUNT):
            handlers[f"ticket_{index + 1}"] = (
                lambda i=index: self.tabs.setCurrentIndex(i)
            )
        return handlers

    def _cash_action(self, method: str, *args) -> None:
        """Delega en la vista de Caja sin que el POS conozca sus internos."""
        view = getattr(self.window(), "cash", None)
        if view is None:
            return
        getattr(view, method)(*args)

    def _next_ticket(self) -> None:
        """F5, como en Eleventa: pasar al siguiente ticket (da la vuelta)."""
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % CART_COUNT)

    def _free_ticket(self) -> None:
        """F6: dejar este ticket como está y atender a otro cliente.

        En Eleventa se "deja pendiente" con un nombre; aquí los cuatro tickets
        ya están a la vista, así que basta con saltar al primero vacío.
        """
        current = self.tabs.currentIndex()
        for offset in range(1, CART_COUNT + 1):
            index = (current + offset) % CART_COUNT
            if self.sale_tabs[index].cart.is_empty():
                self.tabs.setCurrentIndex(index)
                return
        warn(self, "Sin tickets libres", "Los cuatro tickets tienen artículos. Cobra o vacía uno primero.")

    def _show_day_sales(self) -> None:
        from zyra.ui.dialogs import DaySalesDialog

        DaySalesDialog(self).exec()
        self.refresh()

    def _show_calculator(self) -> None:
        from zyra.ui.dialogs import ChangeCalculatorDialog

        tab = self._current()
        total = tab.cart.total if tab is not None else 0.0
        ChangeCalculatorDialog(total, self).exec()
        self.refresh()

    def _focus_search(self) -> None:
        tab = self._current()
        if tab is not None:
            tab.txt_scan.setFocus()
            tab.txt_scan.selectAll()

    def _clear_search(self) -> None:
        tab = self._current()
        if tab is not None:
            tab.clear_search()

    def _cancel_current(self) -> None:
        tab = self._current()
        if tab is not None:
            tab._clear_cart()

    def _show_help(self) -> None:
        from zyra.services import auth_service

        lineas = ["EN LA VENTA"]
        lineas += [f"{s.key}  ·  {s.label} — {s.hint}" for s in allowed_shortcuts(auth_service.can, include_hidden=True)]
        lineas += ["", "CON EL BUSCADOR VACÍO"]
        lineas += [f"{key}  ·  {hint}" for key, hint in CART_KEYS]
        lineas += ["", "SECCIONES (en toda la app)"]
        lineas += [f"{key}  ·  {section}" for key, section in NAV_SHORTCUTS]
        lineas += ["Ctrl+1 … Ctrl+9  ·  Cada sección de la barra lateral"]
        inform(self, "Atajos de teclado", "\n".join(lineas))

    def _mark_busy(self, index: int, busy: bool) -> None:
        """Marca los tickets que tienen artículos.

        Con cuatro clientes a la vez, cobrar el ticket equivocado es el error
        más caro que puede cometer el cajero.

        La marca es por pestaña, no por QSS: una propiedad dinámica en el
        QTabBar aplica a *todas* las pestañas a la vez, que fue justo el bug —
        se pintaban las cuatro como ocupadas.
        """
        self._busy[index] = busy
        bar = self.tabs.tabBar()
        prefix = self._tab_prefix(index)
        bar.setTabText(index, f"{prefix}  •" if busy else prefix)
        bar.setTabTextColor(index, QColor(ACCENT_500) if busy else QColor())
        bar.setTabToolTip(
            index,
            f"{prefix}: ticket con artículos sin cobrar" if busy else f"{prefix}: vacío",
        )

    def _tab_prefix(self, index: int) -> str:
        # Por el ancho real del POS, no por el de la ventana: con la barra
        # lateral abierta, en un monitor de 1280 salían "1 2 3 4" pelones.
        return f"{index + 1}" if self.width() < 900 else f"Cliente {index + 1}"

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < len(self.sale_tabs):
            self.sale_tabs[index].focus_input()

    def _current(self) -> SaleTab | None:
        widget = self.tabs.currentWidget()
        return widget if isinstance(widget, SaleTab) else None

    def _checkout_current(self) -> None:
        tab = self._current()
        if tab is not None:
            tab.checkout()

    def _quick_create_current(self) -> None:
        tab = self._current()
        if tab is not None:
            tab._quick_create()

    def refresh(self) -> None:
        self.shortcut_bar.refresh()
        for ticket in self.sale_tabs:
            ticket.btn_quick.setVisible(auth_service.can("alta_rapida_producto"))
        tab = self._current()
        if tab is not None:
            tab.focus_input()
            if tab.txt_scan.text():
                tab._schedule_search(tab.txt_scan.text())

    def on_leave(self) -> None:
        for ticket in self.sale_tabs:
            ticket._search_timer.stop()

    def on_breakpoint_changed(
        self, breakpoint: Breakpoint, previous: Breakpoint | None
    ) -> None:
        """En pantalla angosta, los tickets se numeran en vez de nombrarse."""
        for index in range(len(self.sale_tabs)):
            self._mark_busy(index, self._busy[index])
