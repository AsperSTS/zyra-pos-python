"""Resumen por día de una base de Zyra (o de una importada de Eleventa), para compararlo con los reportes de Eleventa.

Lee el archivo SQLite directamente y en solo lectura: sirve igual con la base en uso que con una importación que todavía no
se ha adoptado. Todo se suma en centavos enteros y se muestra con dos decimales.

Qué es cada cifra (para compararla con lo que dice Eleventa ese día):
* Tickets / total: ventas cobradas (no canceladas); el total ya trae los descuentos.
* Canceladas: tickets que se cancelaron ese día.
* Efectivo del día: ventas en efectivo − devoluciones en efectivo + entradas − salidas de efectivo de ese día. NO incluye el
  fondo con el que se abrió la caja.
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from zyra.core.formatting import fmt_money, fmt_qty

CASH = "efectivo"


@dataclass(frozen=True)
class DaySummary:
    day: str  # AAAA-MM-DD
    tickets: int
    total: int  # centavos
    cancelled: int
    by_method: dict[str, int]
    refunds: int  # centavos devueltos ese día
    cash_in: int
    cash_out: int
    refunds_cash: int = 0  # de lo devuelto, lo que salió del cajón

    @property
    def cash(self) -> int:
        return self.by_method.get(CASH, 0) - self.refunds_cash + self.cash_in - self.cash_out


@dataclass(frozen=True)
class StockLine:
    code: str
    name: str
    stock: int  # milésimas
    sold_30d: int = 0  # milésimas vendidas en los 30 días anteriores


@dataclass(frozen=True)
class Summary:
    source: str
    days: list[DaySummary] = field(default_factory=list)
    stock: list[StockLine] = field(default_factory=list)
    last_day: str | None = None


def _connect(path: Path) -> sqlite3.Connection:
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def last_sale_day(con: sqlite3.Connection) -> str | None:
    row = con.execute("SELECT MAX(date(date)) FROM sales WHERE status = 'cerrada'").fetchone()
    return row[0] if row else None


def _day(con: sqlite3.Connection, day: str) -> DaySummary:
    tickets, total = con.execute(
        "SELECT COUNT(*), COALESCE(SUM(total), 0) FROM sales WHERE status = 'cerrada' AND date(date) = ?", (day,)
    ).fetchone()
    cancelled = con.execute(
        "SELECT COUNT(*) FROM sales WHERE status = 'cancelada' AND date(date) = ?", (day,)
    ).fetchone()[0]
    by_method = dict(con.execute(
        "SELECT payment_method, COALESCE(SUM(total), 0) FROM sales WHERE status = 'cerrada' AND date(date) = ? "
        "GROUP BY payment_method", (day,)).fetchall())
    refunds, refunds_cash = con.execute(
        "SELECT COALESCE(SUM(r.total), 0), COALESCE(SUM(CASE WHEN r.method = 'efectivo' THEN r.total ELSE 0 END), 0) "
        "FROM refunds r JOIN sales s ON s.id = r.sale_id WHERE s.status = 'cerrada' AND date(r.date) = ?", (day,)
    ).fetchone()
    cash_in, cash_out = con.execute(
        "SELECT COALESCE(SUM(CASE WHEN move_type = 'entrada' THEN amount ELSE 0 END), 0), "
        "COALESCE(SUM(CASE WHEN move_type IN ('salida', 'retiro') THEN amount ELSE 0 END), 0) "
        "FROM cash_movements WHERE date(date) = ?", (day,)
    ).fetchone()
    return DaySummary(day, tickets, total, cancelled, by_method, refunds, cash_in, cash_out, refunds_cash)


def _stock(con: sqlite3.Connection, end_day: str, codes: list[str] | None, top: int) -> list[StockLine]:
    since = (date.fromisoformat(end_day) - timedelta(days=30)).isoformat()
    sold = dict(con.execute(
        "SELECT i.product_id, SUM(i.quantity) FROM sale_items i JOIN sales s ON s.id = i.sale_id "
        "WHERE s.status = 'cerrada' AND date(s.date) > ? AND date(s.date) <= ? AND i.product_id IS NOT NULL "
        "GROUP BY i.product_id", (since, end_day)).fetchall())
    if codes:
        marks = ",".join("?" for _ in codes)
        rows = con.execute(
            f"SELECT id, barcode, name, stock, internal_code FROM products "  # noqa: S608
            f"WHERE barcode IN ({marks}) OR internal_code IN ({marks})", [*codes, *codes]).fetchall()
        order = {c: i for i, c in enumerate(codes)}
        rows.sort(key=lambda r: order.get(r[1], order.get(r[4], 999)))
        rows = [r[:4] for r in rows]
    else:
        revenue = con.execute(
            "SELECT i.product_id, SUM(i.subtotal) FROM sale_items i JOIN sales s ON s.id = i.sale_id "
            "WHERE s.status = 'cerrada' AND date(s.date) > ? AND date(s.date) <= ? AND i.product_id IS NOT NULL "
            "GROUP BY i.product_id ORDER BY 2 DESC, 1 LIMIT ?", (since, end_day, top)).fetchall()
        ids = [r[0] for r in revenue]
        by_id = {r[0]: r for r in con.execute(
            f"SELECT id, barcode, name, stock FROM products WHERE id IN ({','.join('?' for _ in ids) or 'NULL'})", ids)}  # noqa: S608
        rows = [by_id[i] for i in ids if i in by_id]
    return [StockLine(code, name, stock or 0, sold.get(pid, 0)) for pid, code, name, stock in rows]


def summarize(path: Path, days: int = 7, end_day: str | None = None, product_codes: list[str] | None = None, top: int = 10) -> Summary:
    """Los últimos `days` días que terminan en `end_day` (por omisión, el último día con ventas) y las existencias de unos productos."""
    con = _connect(Path(path))
    try:
        last = end_day or last_sale_day(con)
        if last is None:
            return Summary(str(path))
        end = date.fromisoformat(last)
        wanted = [(end - timedelta(days=n)).isoformat() for n in range(days - 1, -1, -1)]
        return Summary(str(path), [_day(con, d) for d in wanted], _stock(con, last, product_codes, top), last)
    finally:
        con.close()


def render(summary: Summary) -> str:
    if summary.last_day is None:
        return "No hay ventas cobradas en esa base."
    lines = [
        f"Resumen de {Path(summary.source).name} (hasta el {summary.last_day})",
        "Efectivo del día = ventas en efectivo − devoluciones en efectivo + entradas − salidas (sin el fondo de caja).",
        "",
        f"{'Día':<11}{'Tickets':>8}{'Total':>14}{'Cancel.':>8}{'Efectivo':>14}{'Devuelto':>12}",
    ]
    for d in summary.days:
        lines.append(f"{d.day:<11}{d.tickets:>8}{fmt_money(d.total / 100):>14}{d.cancelled:>8}"
                     f"{fmt_money(d.cash / 100):>14}{fmt_money(d.refunds / 100):>12}")
    methods = sorted({m for d in summary.days for m in d.by_method})
    if len(methods) > 1:
        lines += ["", "Por forma de pago: " + "; ".join(
            f"{m} " + fmt_money(sum(d.by_method.get(m, 0) for d in summary.days) / 100) for m in methods)]
    if summary.stock:
        lines += ["", f"{'Existencias':<14}{'Producto':<34}{'Hay':>10}{'Vendido 30 d':>14}"]
        for s in summary.stock:
            lines.append(f"{s.code:<14}{s.name[:32]:<34}{fmt_qty(s.stock / 1000):>10}{fmt_qty(s.sold_30d / 1000):>14}")
    return "\n".join(lines)


def write_csv(summary: Summary, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["dia", "tickets", "total", "canceladas", "efectivo", "devuelto"])
        for d in summary.days:
            writer.writerow([d.day, d.tickets, f"{d.total / 100:.2f}", d.cancelled, f"{d.cash / 100:.2f}", f"{d.refunds / 100:.2f}"])
        writer.writerow([])
        writer.writerow(["codigo", "producto", "existencia", "vendido_30_dias"])
        for s in summary.stock:
            writer.writerow([s.code, s.name, f"{s.stock / 1000:g}", f"{s.sold_30d / 1000:g}"])
