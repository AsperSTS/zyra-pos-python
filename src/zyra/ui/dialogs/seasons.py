"""Temporadas: qué meses venden más o menos que un mes normal, y qué preparar antes de la próxima."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QVBoxLayout

from zyra.config.theme import DANGER, SPACE, SUCCESS, WARNING
from zyra.core.formatting import fmt_money
from zyra.services import seasons_service
from zyra.ui.helpers import ALIGN_RIGHT, cell, label, money_cell
from zyra.ui.widgets import SecondaryButton, StyledTable

COL_MONTH, COL_AVG, COL_SHARE, COL_INDEX, COL_KIND = range(5)


class SeasonsDialog(QDialog):
    def __init__(self, parent=None, now=None):
        super().__init__(parent)
        self.setWindowTitle("Temporadas")
        self.setMinimumSize(640, 460)
        self.profile = seasons_service.profile(now)
        self.heads_up = seasons_service.upcoming_peak(now)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[3])
        layout.addWidget(label("Temporadas", role="title"))
        resumen = label(self._summary(), role="subtitle")
        resumen.setWordWrap(True)
        layout.addWidget(resumen)

        self.lbl_heads_up = label(self._heads_up_text(), role="section")
        self.lbl_heads_up.setWordWrap(True)
        self.lbl_heads_up.setVisible(bool(self.lbl_heads_up.text()))
        layout.addWidget(self.lbl_heads_up)

        self.table = StyledTable(
            ["MES", "VENTAS DE UN MES", "% DEL AÑO", "VS UN MES NORMAL", ""],
            stretch_column=COL_MONTH,
            numeric_columns=(COL_AVG, COL_SHARE, COL_INDEX),
        )
        self._fill()
        layout.addWidget(self.table, 1)

        for nota in self.profile.notes:
            aviso = label(nota, role="caption")
            aviso.setWordWrap(True)
            layout.addWidget(aviso)

        buttons = QHBoxLayout()
        buttons.addStretch()
        close = SecondaryButton("Cerrar")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        layout.addLayout(buttons)

    def _summary(self) -> str:
        p = self.profile
        if not p.complete_months:
            return "Todavía no hay un mes completo de ventas para comparar."
        return (f"Con {p.complete_months} meses completos de ventas. Un mes normal vende {fmt_money(p.normal_month)}; "
                "cada mes se compara contra eso.")

    def _heads_up_text(self) -> str:
        stat = self.heads_up
        if stat is None:
            return ""
        texto = f"{stat.name.capitalize()} suele vender {stat.index:.0f} % de un mes normal."
        if stat.top_categories:
            nombres = ", ".join(n.title() for n, _ in stat.top_categories)
            texto += f" Lo que más se mueve: {nombres}. Conviene preparar el inventario con anticipación."
        return texto

    def _fill(self) -> None:
        meses = self.profile.months
        self.table.setRowCount(len(meses))
        for row, m in enumerate(meses):
            self.table.setItem(row, COL_MONTH, cell(m.name.capitalize()))
            if not m.has_data:
                for col in (COL_AVG, COL_SHARE, COL_INDEX):
                    self.table.setItem(row, col, cell("—", align=ALIGN_RIGHT))
                self.table.setItem(row, COL_KIND, cell("sin datos"))
                continue
            color = SUCCESS if m.kind == "fuerte" else DANGER if m.kind == "flojo" else None
            self.table.setItem(row, COL_AVG, money_cell(m.average_revenue))
            self.table.setItem(row, COL_SHARE, cell(f"{m.share_pct:.1f} %", align=ALIGN_RIGHT))
            self.table.setItem(row, COL_INDEX, cell(f"{m.index - 100:+.0f} %", color=color, bold=m.kind != "normal", align=ALIGN_RIGHT))
            detalle = {"fuerte": "temporada fuerte", "flojo": "temporada floja"}.get(m.kind, "")
            if m.occurrences == 1:
                detalle = (detalle + " · " if detalle else "") + "visto una vez"
            self.table.setItem(row, COL_KIND, cell(detalle, color=color if m.kind != "normal" else WARNING if m.occurrences == 1 else None))
