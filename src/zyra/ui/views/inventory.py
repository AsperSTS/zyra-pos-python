"""Inventario: catálogo, existencias, entradas de mercancía y códigos.

## Lo que se corrigió

- Los botones de *Acciones* salían como **rectángulos vacíos** (emojis que no
  se dibujaban dentro de la celda): no se distinguía editar de desactivar.
- **La entrada de mercancía no se podía registrar desde ninguna pantalla.** El
  diálogo con la decisión de precio ("subir sólo cuando se acabe lo viejo")
  existía y tenía pruebas, pero nada lo abría. Tampoco los códigos múltiples.

## Filtros de un clic

*Todos · Stock bajo · Agotados · Sin código*, con su conteo. Es lo que se busca
al hacer pedido al proveedor: "¿qué me falta?" sin tener que ordenar columnas.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.data.models.catalog import CODE_INTERNAL
from zyra.services import auth_service, catalog_service, reports_service
from zyra.services.catalog_service import CatalogError, ProductRow
from zyra.ui.dialogs import ProductDialog, StockEntryDialog
from zyra.ui.dialogs.barcodes import BarcodesDialog
from zyra.ui.helpers import ALIGN_RIGHT, cell, confirm, error, inform, money_cell
from zyra.ui.responsive import FlowRow, ResponsiveGrid
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    DRAW_ROLE,
    ActionsDelegate,
    BadgeDelegate,
    Card,
    KPICard,
    PrimaryButton,
    SearchLineEdit,
    RowAction,
    SecondaryButton,
    SegmentedControl,
    StyledCombo,
    TableWithEmptyState,
)

COL_CODE, COL_NAME, COL_CATEGORY, COL_COST, COL_PRICE, COL_MARGIN, COL_STOCK, COL_ACTIONS = range(8)
SEARCH_DEBOUNCE_MS = 250

FILTER_ALL = "todos"
FILTER_LOW = "bajo"
FILTER_OUT = "agotados"
FILTER_NO_BARCODE = "sin_codigo"


class InventoryView(BaseView):
    cache_by_revision = True  # solo depende de los datos: si nada cambió, no se vuelve a armar
    title = "Inventario"
    subtitle = "Catálogo y existencias"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._all: list[ProductRow] = []
        self._rows: list[ProductRow] = []
        self._filter = FILTER_ALL

        layout = self.build_root()
        header = self.build_header(layout)

        self.btn_export = SecondaryButton("Exportar", "exportar")
        self.btn_export.setToolTip("Guardar el catálogo en un archivo para Excel")
        self.btn_export.clicked.connect(self._export_csv)
        self.btn_new = PrimaryButton("Nuevo producto", "agregar")
        self.btn_new.clicked.connect(self._create)
        self.btn_print = SecondaryButton("Imprimir códigos", "imprimir")
        self.btn_print.setToolTip("Hoja para escanear desde la caja, o etiquetas para pegar")
        self.btn_print.clicked.connect(self._print_codes)
        header.addWidget(self.btn_export)
        header.addWidget(self.btn_print)
        header.addWidget(self.btn_new)

        self.metrics = ResponsiveGrid(min_item_width=180)
        layout.addWidget(self.metrics)

        layout.addWidget(self._build_toolbar())

        self.table = TableWithEmptyState(
            ["CÓDIGO", "PRODUCTO", "CATEGORÍA", "COSTO", "PRECIO", "MARGEN", "EXISTENCIA", ""],
            empty_icon="inventario",
            empty_title="No hay productos que coincidan",
            empty_hint="Cambie el filtro o la búsqueda, o registre un producto nuevo.",
            stretch_column=COL_NAME,
            numeric_columns=(COL_COST, COL_PRICE, COL_MARGIN),
        )
        for column, width in ((COL_CODE, 150), (COL_CATEGORY, 140), (COL_COST, 105), (COL_PRICE, 110), (COL_MARGIN, 90), (COL_STOCK, 150)):
            self.table.table.fix_column_width(column, width)
        self.table.table.fix_column_width(COL_ACTIONS, 180)
        # Filas de 48 px: con botones de acción, las de 40 los recortaban.
        self.table.table.set_touch_mode(True)
        self.table.table.cellDoubleClicked.connect(lambda row, _col: self._edit(row))
        # La existencia y las acciones se PINTAN (no son widgets por fila): ver `ui/widgets/delegates.py`.
        table = self.table.table
        table.setMouseTracking(True)
        table.setItemDelegateForColumn(COL_STOCK, BadgeDelegate(table))
        self._actions_delegate = ActionsDelegate(table)
        self._actions_delegate.triggered.connect(self._on_row_action)
        table.setItemDelegateForColumn(COL_ACTIONS, self._actions_delegate)

        card = Card()
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
        card_layout.addWidget(self.table)
        layout.addWidget(card, 1)

        # Teclear en el buscador disparaba un query por letra; el debounce
        # espera a que el usuario deje de escribir.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self.refresh)

    def _build_toolbar(self) -> QWidget:
        row_widget = FlowRow()

        self.txt_search = SearchLineEdit("Buscar por nombre o código…")
        self.txt_search.setMinimumWidth(260)
        self.txt_search.textChanged.connect(lambda _: self._search_timer.start())

        self.cmb_category = StyledCombo(min_width=190)
        self.cmb_category.currentIndexChanged.connect(lambda _: self.refresh())

        self.filters = SegmentedControl(
            [
                (FILTER_ALL, "Todos"),
                (FILTER_LOW, "Stock bajo"),
                (FILTER_OUT, "Agotados"),
                (FILTER_NO_BARCODE, "Sin código"),
            ],
            FILTER_ALL,
        )
        self.filters.changed.connect(self._on_filter)

        row_widget.add(self.txt_search)
        row_widget.add(self.cmb_category)
        row_widget.add(self.filters)
        return row_widget

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        self._reload_categories()
        search = self.txt_search.text().strip()
        category_id = self.cmb_category.currentData()
        self._all = catalog_service.list_products(search, category_id)
        self._apply_filter()
        self._render_metrics()
        self._update_permissions()

    def _reload_categories(self) -> None:
        current = self.cmb_category.currentData()
        options = [(-1, "Todas las categorías"), *catalog_service.list_categories()]
        self.cmb_category.set_options(options, current if current is not None else -1)

    def _on_filter(self, key: str) -> None:
        self._filter = key
        self._apply_filter()

    def _apply_filter(self) -> None:
        rows = self._all
        if self._filter == FILTER_LOW:
            rows = [r for r in rows if 0 < r.stock <= r.stock_min]
        elif self._filter == FILTER_OUT:
            rows = [r for r in rows if r.stock <= 0]
        elif self._filter == FILTER_NO_BARCODE:
            rows = [r for r in rows if r.code_type == CODE_INTERNAL]
        self._rows = rows
        self._render_table()

    def _render_metrics(self) -> None:
        stats = catalog_service.inventory_stats(self._all)
        agotados = sum(1 for r in self._all if r.stock <= 0)
        bajos = sum(1 for r in self._all if 0 < r.stock <= r.stock_min)
        self.metrics.set_widgets(
            [
                KPICard(
                    "Invertido en mercancía",
                    fmt_money(stats["stock_value"]),
                    "inventario",
                    subtitle=f"{fmt_qty(stats['total'])} productos, a costo",
                    hero=True,
                ),
                KPICard(
                    "Valor a precio de venta",
                    fmt_money(stats["retail_value"]),
                    "etiqueta",
                    subtitle=f"ganancia posible {fmt_money(stats['retail_value'] - stats['stock_value'])}",
                    tone="success",
                ),
                KPICard(
                    "Stock bajo",
                    fmt_qty(bajos),
                    "alerta",
                    accent=WARNING if bajos else "",
                    subtitle="por resurtir",
                    tone="warning" if bajos else "neutral",
                ),
                KPICard(
                    "Agotados",
                    fmt_qty(agotados),
                    "error",
                    accent=DANGER if agotados else "",
                    subtitle="no se pueden vender",
                    tone="danger" if agotados else "neutral",
                ),
            ]
        )

    def _render_table(self) -> None:
        tabla = self.table.table
        tabla.setUpdatesEnabled(False)  # una sola pintada al final, no una por celda
        try:
            self._fill_table(tabla)
        finally:
            tabla.setUpdatesEnabled(True)

    def _fill_table(self, tabla) -> None:
        self.table.set_row_count(len(self._rows))
        self._actions_delegate.clear_hover()
        actions = self._row_actions(auth_service.can("editar_producto"), auth_service.can("entrada_stock"))

        for row, product in enumerate(self._rows):
            tabla.setItem(row, COL_CODE, cell(product.display_code, tooltip=_codes_tooltip(product)))
            name = product.name
            if product.barcode_count > 1:
                name = f"{name}   ·  {product.barcode_count} códigos"
            tabla.setItem(row, COL_NAME, cell(name, bold=True, tooltip=name))
            tabla.setItem(row, COL_CATEGORY, cell(product.category_name.title()))
            tabla.setItem(row, COL_COST, money_cell(product.cost_price) if product.cost_known else cell("—", align=ALIGN_RIGHT))
            tabla.setItem(row, COL_PRICE, money_cell(product.sale_price, bold=True))
            tabla.setItem(
                row,
                COL_MARGIN,
                cell("—", align=ALIGN_RIGHT) if product.margin_pct is None
                else cell(f"{product.margin_pct:.0f}%", color=_margin_color(product.margin_pct), align=ALIGN_RIGHT),
            )
            stock = cell("")
            stock.setData(DRAW_ROLE, _stock_badge(product))
            tabla.setItem(row, COL_STOCK, stock)
            acciones = cell("")
            acciones.setData(DRAW_ROLE, actions)  # la misma lista para todas las filas: lo que el rol puede hacer
            acciones.setFlags(acciones.flags() & ~Qt.ItemIsSelectable)
            tabla.setItem(row, COL_ACTIONS, acciones)
        self._update_columns()

    def _update_columns(self) -> None:
        # Priorizar nombre, precio, existencia y acciones en pantallas chicas.
        # Los demás datos siguen disponibles en Editar producto.
        compact = self.width() < 1180
        for column in (COL_CATEGORY, COL_COST, COL_MARGIN):
            self.table.table.setColumnHidden(column, compact)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "table"):
            self._update_columns()

    @staticmethod
    def _row_actions(can_edit: bool, can_stock: bool) -> list[RowAction]:
        """Acciones con ícono y descripción. Sólo las que el rol puede usar."""
        actions = []
        if can_stock:
            actions.append(RowAction("entrada", "entrada", "Registrar entrada de mercancía"))
        if can_edit:
            actions += [
                RowAction("editar", "editar", "Editar producto"),
                RowAction("codigos", "codigo", "Códigos de barras"),
                RowAction("quitar", "borrar", "Desactivar producto", danger=True),
            ]
        return actions

    def _on_row_action(self, row: int, key: str) -> None:
        {"entrada": self._stock_entry, "editar": self._edit, "codigos": self._barcodes, "quitar": self._deactivate}[key](row)

    def _update_permissions(self) -> None:
        self.btn_new.setVisible(auth_service.can("editar_producto"))
        self.btn_export.setVisible(auth_service.can("exportar"))
        self.btn_print.setVisible(auth_service.can("imprimir_codigos"))

    # ── Acciones ─────────────────────────────────────────────────────────

    def _product_at(self, row: int) -> ProductRow | None:
        if not (0 <= row < len(self._rows)):
            return None
        return catalog_service.get_product(self._rows[row].id)

    def _create(self) -> None:
        # El diálogo guarda solo y se queda abierto si algo falla.
        if ProductDialog(parent=self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def _edit(self, row: int) -> None:
        if not auth_service.can("editar_producto"):
            return
        product = self._product_at(row)
        if product is None:
            self.refresh()
            return
        if ProductDialog(product=product, parent=self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def _stock_entry(self, row: int) -> None:
        product = self._product_at(row)
        if product is None:
            return
        if StockEntryDialog(product, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def _barcodes(self, row: int) -> None:
        product = self._product_at(row)
        if product is None:
            return
        dialog = BarcodesDialog(product, self)
        dialog.exec()
        if dialog.changed:
            self.refresh()

    def _deactivate(self, row: int) -> None:
        product = self._product_at(row)
        if product is None:
            return
        if not confirm(
            self,
            "Desactivar producto",
            f"¿Desactivar {product.name}?\n\n"
            "Deja de aparecer en la caja y en el inventario, pero su historial de "
            "ventas se conserva.",
            dangerous=True,
        ):
            return
        try:
            catalog_service.deactivate_product(product.id)
        except CatalogError as exc:
            error(self, "Error", str(exc))
            return
        self.refresh()

    def _print_codes(self) -> None:
        from zyra.ui.dialogs.print_codes import PrintCodesDialog

        PrintCodesDialog(self._rows, self).exec()

    def _export_csv(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(self, "Exportar catálogo", "inventario.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            count = reports_service.export_inventory_csv(path)
        except OSError as exc:
            error(self, "Error", f"No se pudo escribir el archivo.\n{exc}")
            return
        inform(self, "Exportado", f"{count} productos guardados en:\n{path}")


def _margin_color(margin: float) -> str:
    if margin >= 30:
        return SUCCESS
    if margin >= 15:
        return WARNING
    return DANGER


def _stock_badge(product: ProductRow) -> tuple[str, str, str]:
    """Existencia con su estado: (texto, tono, descripción). Texto + color, nunca sólo color."""
    cantidad = fmt_qty(product.stock)
    if product.stock <= 0:
        text, tone = "Agotado", "danger"
    elif product.is_low_stock:
        text, tone = f"{cantidad} · bajo", "warning"
    else:
        text, tone = cantidad, "neutral"
    return text, tone, f"Existencia {cantidad} · mínimo {fmt_qty(product.stock_min)}"


def _codes_tooltip(product: ProductRow) -> str:
    codes = [product.barcode, *product.extra_barcodes]
    kind = "Código interno (sin código de fábrica)" if product.code_type == CODE_INTERNAL else "Código de barras"
    return f"{kind}\n" + "\n".join(codes)
