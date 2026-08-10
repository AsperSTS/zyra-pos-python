"""Alta y edición de productos."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QVBoxLayout

from zyra.config.theme import COLOR_PRIMARY
from zyra.services import catalog_service
from zyra.services.catalog_service import ProductRow
from zyra.ui.widgets import FormInput, PrimaryButton, SecondaryButton, StyledCombo


class ProductDialog(QDialog):
    def __init__(self, product: ProductRow | None = None, parent=None):
        super().__init__(parent)
        self.product = product
        is_edit = product is not None
        self.setWindowTitle(f"Editar: {product.name}" if is_edit else "Nuevo Producto")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        heading = QLabel("Editar Producto" if is_edit else "Nuevo Producto")
        heading.setStyleSheet(
            f"font-size:18px; font-weight:800; color:{COLOR_PRIMARY};"
        )
        layout.addWidget(heading)

        self.inp_barcode = FormInput("Ej: 7501234567890")
        self.inp_name = FormInput("Nombre del producto")
        self.inp_desc = FormInput("Descripción breve (opcional)")
        self.inp_cost = FormInput("0.00")
        self.inp_price = FormInput("0.00")
        self.inp_stock = FormInput("0")
        self.inp_min = FormInput("5")

        self.cmb_category = StyledCombo()
        self.cmb_category.addItem("Sin categoría", None)
        for category_id, name in catalog_service.list_categories():
            self.cmb_category.addItem(name, category_id)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("Código de barras *:", self.inp_barcode)
        form.addRow("Nombre *:", self.inp_name)
        form.addRow("Descripción:", self.inp_desc)
        form.addRow("Categoría:", self.cmb_category)
        form.addRow("Precio Costo ($):", self.inp_cost)
        form.addRow("Precio Venta ($) *:", self.inp_price)
        form.addRow("Stock actual:", self.inp_stock)
        form.addRow("Stock mínimo:", self.inp_min)
        layout.addLayout(form)

        if product is not None:
            self._fill_from(product)

        btn_save = PrimaryButton("Guardar", "💾")
        btn_save.setMinimumHeight(44)
        btn_save.setDefault(True)
        btn_save.clicked.connect(self.accept)
        btn_cancel = SecondaryButton("Cancelar")
        btn_cancel.setMinimumHeight(44)
        btn_cancel.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_save)
        layout.addLayout(buttons)

    def _fill_from(self, product: ProductRow) -> None:
        self.inp_barcode.setText(product.barcode)
        self.inp_name.setText(product.name)
        self.inp_desc.setText(product.description)
        self.inp_cost.setText(f"{product.cost_price:g}")
        self.inp_price.setText(f"{product.sale_price:g}")
        self.inp_stock.setText(f"{product.stock:g}")
        self.inp_min.setText(f"{product.stock_min:g}")
        if product.category_id:
            index = self.cmb_category.findData(product.category_id)
            if index >= 0:
                self.cmb_category.setCurrentIndex(index)

    def get_data(self) -> dict | None:
        """None si algún número no se puede interpretar."""
        try:
            return {
                "barcode": self.inp_barcode.text().strip(),
                "name": self.inp_name.text().strip(),
                "description": self.inp_desc.text().strip(),
                "cost_price": float(self.inp_cost.text() or 0),
                "sale_price": float(self.inp_price.text() or 0),
                "stock": float(self.inp_stock.text() or 0),
                "stock_min": float(self.inp_min.text() or 5),
                "category_id": self.cmb_category.currentData(),
            }
        except ValueError:
            return None
