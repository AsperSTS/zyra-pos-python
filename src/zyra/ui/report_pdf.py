"""PDF vectorial de negocio: no usa widgets ni sesiones de base de datos."""

from __future__ import annotations

import math

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPageSize, QPainter, QPdfWriter

from zyra.core.formatting import fmt_money, fmt_money_short, fmt_qty

LEFT, RIGHT, TOP, BOTTOM = 42, 570, 54, 734
WIDTH = RIGHT - LEFT


class ReportCanvas:
    def __init__(self, writer, snapshot, checkpoint):
        self.writer, self.snapshot, self.checkpoint = writer, snapshot, checkpoint
        self.painter = QPainter(writer)
        if not self.painter.isActive():
            raise OSError("No se pudo abrir el documento PDF.")
        self.page = 1
        self.y = TOP

    def font(self, size=9, bold=False):
        font = QFont()
        font.setFamilies(["Arial", "DejaVu Sans", "Helvetica"])
        font.setPointSizeF(size)
        font.setBold(bold)
        self.painter.setFont(font)
        return QFontMetricsF(font, self.writer)

    def header(self):
        self.font(9, True)
        self.painter.setPen(QColor("#202126"))
        title = "ZYRA | REPORTE DEL NEGOCIO" + (" | DEMO" if self.snapshot.demo else "")
        self.painter.drawText(LEFT, 36, title)
        self.font(8)
        self.painter.drawText(QRectF(LEFT, 751, WIDTH, 16), Qt.AlignLeft,
                              f"{self.snapshot.captured_at:%d/%m/%Y %H:%M} | Página {self.page}" + (" | DEMO - datos de práctica" if self.snapshot.demo else ""))

    def ensure(self, height):
        self.checkpoint()
        if self.y + height > BOTTOM:
            self.header()
            if not self.writer.newPage():
                raise OSError("No se pudo crear una página del PDF.")
            self.page += 1
            self.y = TOP
            return True
        return False

    def lines(self, text, width, size=9, bold=False):
        metrics = self.font(size, bold)
        result = []
        for paragraph in str(text).split("\n"):
            current = ""
            for word in paragraph.split():
                candidate = (current + " " + word).strip()
                if current and metrics.horizontalAdvance(candidate) > width:
                    result.append(current)
                    current = ""
                while metrics.horizontalAdvance(word) > width:
                    length = max(1, int(len(word) * width / metrics.horizontalAdvance(word)))
                    while length > 1 and metrics.horizontalAdvance(word[:length]) > width:
                        length -= 1
                    if current:
                        result.append(current)
                        current = ""
                    result.append(word[:length])
                    word = word[length:]
                current = (current + " " + word).strip()
            result.append(current)
        return result

    def text(self, text, size=9, bold=False, color="#202126"):
        for line in self.lines(text, WIDTH, size, bold):
            self.ensure(size * 1.5)
            self.font(size, bold)
            self.painter.setPen(QColor(color))
            self.painter.drawText(QRectF(LEFT, self.y, WIDTH, size * 1.5), Qt.AlignLeft | Qt.AlignVCenter, line)
            self.y += size * 1.5
        self.y += 5

    def section(self, title):
        self.ensure(80)
        self.y += 8
        self.text(title, 13, True)

    def table(self, headers, widths, rows):
        def heading():
            self.ensure(43)
            self.painter.fillRect(QRectF(LEFT, self.y, WIDTH, 23), QColor("#EDEEF1"))
            x = LEFT
            self.font(8, True)
            self.painter.setPen(QColor("#202126"))
            for title, width in zip(headers, widths, strict=True):
                self.painter.drawText(QRectF(x + 5, self.y, width - 10, 23), Qt.AlignLeft | Qt.AlignVCenter, title)
                x += width
            self.y += 23

        heading()
        for row in rows:
            self.checkpoint()
            cells = [self.lines(value, width - 10, 8) for value, width in zip(row, widths, strict=True)]
            count = max(len(cell) for cell in cells)
            # Una celda extrema continúa por páginas; nunca se recorta el dato.
            offset = 0
            while offset < count:
                if self.y + 20 > BOTTOM:
                    self.ensure(BOTTOM)
                    heading()
                available = max(1, int((BOTTOM - self.y - 8) // 12))
                part = min(count - offset, available)
                height = part * 12 + 8
                self.font(8)
                self.painter.setPen(QColor("#202126"))
                x = LEFT
                for lines, width in zip(cells, widths, strict=True):
                    for index, line in enumerate(lines[offset:offset + part]):
                        self.painter.drawText(QRectF(x + 5, self.y + 4 + index * 12, width - 10, 12), Qt.AlignLeft | Qt.AlignVCenter, line)
                    x += width
                self.y += height
                self.painter.setPen(QColor("#D8DADF"))
                self.painter.drawLine(LEFT, int(self.y), RIGHT, int(self.y))
                offset += part
        self.y += 8

    def chart(self, title, labels, values):
        self.ensure(230)
        self.section(title)
        if not values or not any(values):
            self.text("Sin movimientos para esta gráfica.")
            return
        step = max(1, math.ceil(len(values) / 12))
        if step > 1:
            self.text(f"Gráfica agrupada en bloques de {step} períodos. El detalle conserva los importes exactos.", 8)
        grouped = [(labels[i], sum(values[i:i + step])) for i in range(0, len(values), step)]
        self.ensure(172)
        self.font(7)
        low = min(0, *(value for _, value in grouped))
        high = max(0, *(value for _, value in grouped))
        span = high - low or 1
        top = self.y + 18
        baseline = top + 114 * high / span
        slot = WIDTH / len(grouped)
        for index, (_name, value) in enumerate(grouped):
            self.checkpoint()
            x = LEFT + index * slot
            edge = top + 114 * (high - value) / span
            self.painter.fillRect(QRectF(x + slot * .15, min(edge, baseline), slot * .7, max(1, abs(edge - baseline))), QColor("#B42318" if value < 0 else "#3D4350"))
            self.painter.setPen(QColor("#202126"))
            self.painter.drawText(QRectF(x, max(top - 14, edge - 14) if value >= 0 else baseline - 14, slot, 12), Qt.AlignCenter, fmt_money_short(value))
            # Identificador corto en la gráfica; el nombre completo está en la tabla.
            self.painter.drawText(QRectF(x, self.y + 142, slot, 12), Qt.AlignCenter, str(index + 1))
        self.y += 164
        self.text("Barras numeradas en el orden de la tabla. Valores negativos representan devoluciones netas. Importes en MXN.", 8)


def _draw_logo(canvas, height: float = 48.0) -> None:
    """Logo del negocio arriba del reporte, si hay uno."""
    from zyra.services import branding_service

    image = branding_service.load_logo()
    if image is None:
        return
    width = height * image.width() / image.height()
    canvas.ensure(height + 8)
    canvas.painter.drawImage(QRectF(LEFT, canvas.y, width, height), image)
    canvas.y += height + 8


def render_pdf(snapshot, path, checkpoint=lambda: None):
    writer = QPdfWriter(str(path))
    writer.setResolution(72)
    writer.setPageSize(QPageSize(QPageSize.Letter))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setTitle("Reporte del negocio - Zyra" + (" - DEMO" if snapshot.demo else ""))
    writer.setCreator("Zyra")
    canvas = ReportCanvas(writer, snapshot, checkpoint)
    try:
        report = snapshot.report
        window = report.window
        _draw_logo(canvas)
        canvas.text(snapshot.business_name, 20, True)
        canvas.text(f"Período: {window.start:%d/%m/%Y %H:%M} - {window.end:%d/%m/%Y %H:%M} (fin excluido).", 10)
        canvas.text(f"Existencias y avisos actuales consultados: {snapshot.captured_at:%d/%m/%Y %H:%M}.", 8)
        canvas.section("Resumen financiero | MXN")
        canvas.table(["Concepto", "Importe"], [350, 178], [
            ("Ventas brutas", fmt_money(report.gross_revenue)),
            ("Devoluciones", fmt_money(report.refunds)),
            ("Ingresos netos", fmt_money(report.revenue.value)),
            ("Utilidad conocida", fmt_money(report.profit.value)),
            *([("Ventas con costo conocido", f"{report.cost_coverage_pct:.0f} %")]
              if report.cost_coverage_pct is not None and report.cost_coverage_pct < 99.95 else []),
            ("Gastos registrados", fmt_money(report.expenses)),
            ("Resultado estimado", fmt_money(report.net)),
            ("Tickets", fmt_qty(report.tickets.value)),
            ("Ticket promedio", fmt_money(report.avg_ticket.value)),
        ])
        canvas.text("Ingresos netos = ventas menos devoluciones. Utilidad = ingresos netos menos costo histórico vendido, más costo devuelto. Resultado = utilidad menos gastos. Incluye fiados; no equivale al efectivo en Caja.", 8)
        canvas.chart("Evolución de ingresos netos", [r.label for r in report.rows], [r.net_revenue for r in report.rows])
        canvas.section("Detalle del período")
        canvas.table(["Período", "Tickets", "Ingresos", "Utilidad"], [204, 60, 132, 132],
                     [(r.label, str(r.tickets), fmt_money(r.net_revenue), fmt_money(r.profit)) for r in report.rows])
        canvas.section("Productos por ingresos netos")
        canvas.text("Hasta 8 productos; es un subconjunto de las ventas. Stock actual, no histórico. Códigos alternos agrupados por producto.", 8)
        canvas.table(["Producto", "Cantidad", "Ingresos", "Utilidad", "Stock"], [190, 72, 94, 94, 78],
                     [(p.name + (" (inactivo)" if not p.active else ""), f"{fmt_qty(p.units)} {'pzas' if p.unit == 'PIEZA' else 'granel'}",
                       fmt_money(p.revenue), fmt_money(p.profit or 0), fmt_qty(p.stock)) for p in report.top_products])
        canvas.chart("Categorías | ventas brutas", [c.name for c in snapshot.categories], [c.revenue for c in snapshot.categories])
        canvas.table(["Categoría", "Ingresos brutos", "%"], [310, 130, 88],
                     [(c.name, fmt_money(c.revenue), f"{c.share_pct:.1f}%") for c in snapshot.categories])
        canvas.section("Métodos de pago originales | ingresos netos")
        canvas.table(["Método", "Importe"], [350, 178], [(p.label, fmt_money(p.total)) for p in report.payments])
        canvas.text("Tarjeta y transferencia son registros manuales; no acreditan liquidación bancaria. Los abonos no se cuentan como ventas nuevas.", 8)
        canvas.section("Avisos al corte de datos")
        for notice in snapshot.notices:
            canvas.text(f"{notice.level}: {notice.title}", 10, True)
            canvas.text(notice.detail)
        if not snapshot.notices:
            canvas.text("Sin avisos en los controles de inventario, créditos atrasados y resultado estimado.")
        canvas.text("Este informe contiene agregados y productos. No incluye nombres de clientes, teléfonos, correos, credenciales ni rutas de archivos.", 8)
        canvas.header()
        checkpoint()
        return canvas.page
    finally:
        canvas.painter.end()
