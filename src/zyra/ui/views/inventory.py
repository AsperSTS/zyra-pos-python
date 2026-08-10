"""Inventario: catálogo, stats y alta/edición de productos."""

from __future__ import annotations

from loguru import logger
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    COLOR_DANGER,
    COLOR_SUCCESS,
    COLOR_WARNING,
)
from zyra.core.formatting import fmt_money, fmt_qty
from zyra.services import catalog_service, reports_service
from zyra.services.catalog_service import CatalogError, ProductRow
from zyra.ui.dialogs import ProductDialog
from zyra.ui.helpers import cell, clear_layout, confirm, error, inform, shadow
from zyra.ui.views.base import BaseView
from zyra.ui.widgets import (
    PrimaryButton,
    SearchLineEdit,
    SecondaryButton,
    StatChip,
    StyledCombo,
    StyledTable,
)

COL_ACTIONS = 7
SEARCH_DEBOUNCE_MS = 250


class InventoryView(BaseView):
    title = "Inventario"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[ProductRow] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 24)
        layout.setSpacing(16)

        header = self.build_header(layout)
        self._build_toolbar(header)

        self.stats_row = QHBoxLayout()
        self.stats_row.setSpacing(10)
        layout.addLayout(self.stats_row)

        self.table = StyledTable(
            [
                "CÓDIGO",
                "NOMBRE",
                "CATEGORÍA",
                "COSTO",
                "VENTA",
                "MARGEN %",
                "STOCK",
                "ACCIONES",
            ],
            stretch_column=1,
        )
        shadow(self.table, 10, "#0000000a")
        self.table.cellDoubleClicked.connect(lambda row, _col: self._edit(row))
        layout.addWidget(self.table)

        # Teclear en el buscador disparaba un query por letra; el debounce
        # espera a que el usuario deje de escribir.
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._search_timer.timeout.connect(self.refresh)

        self.refresh()

    def _build_toolbar(self, header: QHBoxLayout) -> None:
        self.txt_search = SearchLineEdit("Buscar por nombre o código...")
        self.txt_search.setFixedWidth(280)
        self.txt_search.textChanged.connect(lambda _: self._search_timer.start())

        self.cmb_category = StyledCombo(min_width=140)
        self.cmb_category.setMinimumHeight(40)
        self.cmb_category.addItem("Todas las categorías", -1)
        for category_id, name in catalog_service.list_categories():
            self.cmb_category.addItem(name, category_id)
        self.cmb_category.currentIndexChanged.connect(lambda _: self.refresh())

        btn_export = SecondaryButton("Exportar CSV", "📤")
        btn_export.clicked.connect(self._export_csv)

        btn_new = PrimaryButton("Nuevo Producto", "＋")
        btn_new.clicked.connect(self._create)

        header.addWidget(self.txt_search)
        header.addWidget(self.cmb_category)
        header.addWidget(btn_export)
        header.addWidget(btn_new)

    # ── Datos ────────────────────────────────────────────────────────────

    def refresh(self) -> None:
        search = self.txt_search.text().strip()
        category_id = self.cmb_category.currentData()
        self._rows = catalog_service.list_products(search, category_id)
        self._render_stats()
        self._render_table()

    def _render_stats(self) -> None:
        stats = catalog_service.inventory_stats(self._rows)
        clear_layout(self.stats_row)
        chips = [
            ("Total productos", fmt_qty(stats["total"]), None),
            (
                "Stock bajo",
                fmt_qty(stats["low_stock"]),
                COLOR_WARNING if stats["low_stock"] else None,
            ),
            ("Valor inventario", fmt_money(stats["stock_value"]), None),
            ("Valor a precio venta", fmt_money(stats["retail_value"]), COLOR_SUCCESS),
        ]
        for label, value, color in chips:
            chip = StatChip(label, value, color) if color else StatChip(label, value)
            self.stats_row.addWidget(chip)
        self.stats_row.addStretch()

    def _render_table(self) -> None:
        self.table.setRowCount(len(self._rows))
        for row, product in enumerate(self._rows):
            self.table.setItem(row, 0, cell(product.barcode))
            self.table.setItem(row, 1, cell(product.name))
            self.table.setItem(row, 2, cell(product.category_name))
            self.table.setItem(row, 3, cell(fmt_money(product.cost_price)))
            self.table.setItem(row, 4, cell(fmt_money(product.sale_price)))
            self.table.setItem(
                row,
                5,
                cell(f"{product.margin_pct:.0f}%", color=_margin_color(product.margin_pct)),
            )

            out_of_stock = product.stock <= 0
            self.table.setItem(
                row,
                6,
                cell(
                    fmt_qty(product.stock),
                    color=COLOR_DANGER
                    if out_of_stock
                    else (COLOR_WARNING if product.is_low_stock else None),
                    bold=out_of_stock,
                ),
            )
            self.table.setCellWidget(row, COL_ACTIONS, self._action_buttons(row))

    def _action_buttons(self, row: int) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)

        btn_edit = _icon_button("✏️", "Editar", "#eff6ff", "#dbeafe")
        btn_edit.clicked.connect(lambda _checked=False, i=row: self._edit(i))
        btn_delete = _icon_button("🗑", "Desactivar", "#fef2f2", "#fee2e2")
        btn_delete.clicked.connect(lambda _checked=False, i=row: self._deactivate(i))

        layout.addWidget(btn_edit)
        layout.addWidget(btn_delete)
        return container

    # ── Acciones ─────────────────────────────────────────────────────────

    def _create(self) -> None:
        dialog = ProductDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.get_data()
        if data is None:
            error(self, "Datos inválidos", "Revisa que precios y stock sean números.")
            return
        try:
            catalog_service.create_product(data)
        except CatalogError as exc:
            error(self, "No se pudo guardar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error creando producto")
            error(self, "Error", str(exc))
            return
        self.refresh()

    def _edit(self, row: int) -> None:
        if not (0 <= row < len(self._rows)):
            return
        product = catalog_service.get_product(self._rows[row].id)
        if product is None:
            self.refresh()
            return

        dialog = ProductDialog(product=product, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        data = dialog.get_data()
        if data is None:
            error(self, "Datos inválidos", "Revisa que precios y stock sean números.")
            return
        try:
            catalog_service.update_product(product.id, data)
        except CatalogError as exc:
            error(self, "No se pudo guardar", str(exc))
            return
        except Exception as exc:
            logger.exception("Error editando producto")
            error(self, "Error", str(exc))
            return
        self.refresh()

    def _deactivate(self, row: int) -> None:
        if not (0 <= row < len(self._rows)):
            return
        product = self._rows[row]
        if not confirm(self, "Desactivar", f"¿Desactivar '{product.name}'?"):
            return
        try:
            catalog_service.deactivate_product(product.id)
        except CatalogError as exc:
            error(self, "Error", str(exc))
            return
        self.refresh()

    def _export_csv(self) -> None:
        path, _filter = QFileDialog.getSaveFileName(
            self, "Exportar CSV", "inventario.csv", "CSV (*.csv)"
        )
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
        return COLOR_SUCCESS
    if margin >= 15:
        return COLOR_WARNING
    return COLOR_DANGER


def _icon_button(text: str, tooltip: str, background: str, hover: str) -> QPushButton:
    button = QPushButton(text)
    button.setFixedSize(30, 30)
    button.setToolTip(tooltip)
    button.setStyleSheet(
        f"""
        QPushButton {{
            background:{background}; border:none; border-radius:6px; font-size:14px;
        }}
        QPushButton:hover {{ background:{hover}; }}
        """
    )
    return button
