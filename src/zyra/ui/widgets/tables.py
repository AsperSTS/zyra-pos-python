"""Tablas.

Además del estilo, resuelven dos cosas que se repetían en cada vista: qué
columna estira y cómo se ve una tabla vacía.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import ROW_HEIGHT_COMFORTABLE, ROW_HEIGHT_COMPACT
from zyra.ui.widgets.cards import EmptyState


class StyledTable(QTableWidget):
    """QTableWidget preconfigurado: sólo lectura, selección por fila, sin grid."""

    #: Alto que pide la tabla al calcular la ventana o el diálogo. Sin tope, una
    #: tabla con muchos renglones estiraba el diálogo (Ventas del día pedía 584 px).
    #: La tabla sigue creciendo con el espacio que sobre y se desplaza dentro.
    IDEAL_MAX_HEIGHT = 120

    def sizeHint(self) -> QSize:  # noqa: N802 - API de Qt
        hint = super().sizeHint()
        return QSize(hint.width(), min(hint.height(), self.IDEAL_MAX_HEIGHT))

    def __init__(
        self,
        headers: list[str],
        stretch_column: int | None = None,
        numeric_columns: tuple[int, ...] = (),
        touch: bool = False,
        parent=None,
    ):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(
            ROW_HEIGHT_COMFORTABLE if touch else ROW_HEIGHT_COMPACT
        )
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)

        self._numeric_columns = numeric_columns
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        if stretch_column is None:
            header.setStretchLastSection(True)
        else:
            header.setSectionResizeMode(stretch_column, QHeaderView.Stretch)
        # Los números alineados a la derecha se comparan de un vistazo.
        for column in numeric_columns:
            if column < self.columnCount():
                item = self.horizontalHeaderItem(column)
                if item:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

    def fix_column_width(self, column: int, width: int) -> None:
        """Ancho fijo real.

        El header usa ResizeToContents, que **ignora** `setColumnWidth`: una
        columna de sólo un botón acababa con ancho cero y el botón invisible.

        Ojo: el `padding: 8px 12px` de las celdas en el QSS también encoge los
        widgets de celda. Una columna con un botón de 32 px necesita ~64.
        """
        self.horizontalHeader().setSectionResizeMode(column, QHeaderView.Fixed)
        self.setColumnWidth(column, width)

    def selected_row(self) -> int | None:
        row = self.currentRow()
        return row if row >= 0 else None

    def setCellWidget(self, row: int, column: int, widget: QWidget | None) -> None:  # noqa: N802
        # Qt elimina el widget anterior en el siguiente ciclo de eventos.
        # Ocultarlo ya evita insignias duplicadas sobre otras columnas al
        # refrescar una tabla con el mismo número de filas.
        previous = self.cellWidget(row, column)
        if previous is not None and previous is not widget:
            previous.hide()
        super().setCellWidget(row, column, widget)

    def set_row_count(self, count: int) -> None:
        self.setRowCount(count)

    def fit_height(self, max_rows: int | None = None) -> None:
        """Alto justo para sus renglones (hasta `max_rows`), sin scroll de más.

        Para tablas chicas dentro de un diálogo, como los conceptos del corte:
        con alto libre, el diálogo les daba lo que sobraba y el último renglón
        ("Salidas de efectivo") quedaba escondido bajo un scroll.
        """
        rows = self.rowCount() if max_rows is None else min(self.rowCount(), max_rows)
        header = self.horizontalHeader().sizeHint().height()
        body = sum(self.rowHeight(r) for r in range(rows)) if rows else self.verticalHeader().defaultSectionSize()
        self.setFixedHeight(header + body + 2 * self.frameWidth() + 4)

    def set_touch_mode(self, touch: bool) -> None:
        self.verticalHeader().setDefaultSectionSize(
            ROW_HEIGHT_COMFORTABLE if touch else ROW_HEIGHT_COMPACT
        )


class TableWithEmptyState(QWidget):
    """Tabla que se cambia por un mensaje cuando no hay filas.

    Una tabla vacía sin explicación se lee como un error de la app.
    """

    def __init__(
        self,
        headers: list[str],
        empty_icon: str = "info",
        empty_title: str = "No hay nada que mostrar",
        empty_hint: str = "",
        stretch_column: int | None = None,
        numeric_columns: tuple[int, ...] = (),
        parent=None,
    ):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._stack = QStackedWidget()
        self.table = StyledTable(
            headers, stretch_column=stretch_column, numeric_columns=numeric_columns
        )
        self._empty = EmptyState(empty_icon, empty_title, empty_hint)

        self._stack.addWidget(self.table)
        self._stack.addWidget(self._empty)
        layout.addWidget(self._stack)

    def set_row_count(self, count: int) -> None:
        self.table.setRowCount(count)
        self._stack.setCurrentIndex(0 if count else 1)

    def setItem(self, row: int, column: int, item) -> None:
        self.table.setItem(row, column, item)

    def setCellWidget(self, row: int, column: int, widget) -> None:
        self.table.setCellWidget(row, column, widget)

    def selected_row(self) -> int | None:
        return self.table.selected_row()

    def set_empty_message(self, title: str, hint: str = "") -> None:
        self._empty.title_label.setText(title)
        self._empty.hint_label.setText(hint)
        self._empty.hint_label.setVisible(bool(hint))
