"""Temporadas: qué meses del año venden más o menos que un mes normal.

Se calcula con las ventas ya registradas (netas de devoluciones), sin pedir nada al dueño. Para no engañar:

* Solo cuentan meses COMPLETOS (el mes en curso y un primer mes que arrancó a mitad no).
* Cada mes del calendario se promedia entre las veces que aparece en la historia (enero de 2024 y de 2025 promedian), así un
  mes que aparece dos veces no pesa el doble.
* El "mes normal" es el promedio de los meses del calendario con datos; el índice de un mes es 100 × su promedio / ese
  mes normal (175 = vende 75 % más que un mes normal).
* Con poca historia se dice: una temporada que solo se ha visto una vez puede ser casualidad.
"""

from __future__ import annotations

import datetime as _dt
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func

from zyra.core.formatting import MONTHS_ES
from zyra.core.serialization import Serializable
from zyra.data.database import session_scope
from zyra.data.models import Category, Product, Sale
from zyra.services.financial_summary import product_movements, revenue_movements

#: Un mes vende "fuerte" desde este índice y "flojo" hasta este otro.
PEAK_INDEX = 130.0
LOW_INDEX = 70.0
#: Con menos meses completos de historia, un índice todavía no dice mucho.
MIN_MONTHS_FOR_FLAGS = 6
#: A cuántos días de que empiece una temporada fuerte se avisa de preparar el inventario.
HEADS_UP_DAYS = 45


@dataclass(frozen=True)
class MonthStat(Serializable):
    month: int  # 1-12
    name: str
    average_revenue: float | None  # promedio de las veces que aparece; None = sin datos de ese mes
    occurrences: int  # cuántos meses completos (de distintos años) respaldan el promedio
    share_pct: float | None  # parte de las ventas de un año típico
    index: float | None  # 100 = un mes normal
    kind: str = "normal"  # "fuerte", "flojo" o "normal"
    top_categories: tuple[tuple[str, float], ...] = ()  # (categoría, % de ese mes); solo en meses fuertes

    @property
    def has_data(self) -> bool:
        return self.average_revenue is not None


@dataclass(frozen=True)
class SeasonProfile(Serializable):
    months: list[MonthStat] = field(default_factory=list)
    complete_months: int = 0
    normal_month: float = 0.0  # ventas de un mes normal
    notes: list[str] = field(default_factory=list)

    @property
    def peaks(self) -> list[MonthStat]:
        return sorted((m for m in self.months if m.kind == "fuerte"), key=lambda m: -(m.index or 0))

    @property
    def lows(self) -> list[MonthStat]:
        return sorted((m for m in self.months if m.kind == "flojo"), key=lambda m: m.index or 0)

    def month(self, number: int) -> MonthStat:
        return self.months[number - 1]


def _month_start(year: int, month: int) -> _dt.datetime:
    return _dt.datetime(year, month, 1)


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _complete_months(db, now: _dt.datetime) -> list[tuple[int, int]]:
    first = db.query(func.min(Sale.date)).scalar()
    if first is None:
        return []
    year, month = first.year, first.month
    if first.day > 7:  # el primer mes arrancó a mitad: no sirve para comparar
        year, month = _next_month(year, month)
    out = []
    while True:
        end_year, end_month = _next_month(year, month)
        if _month_start(end_year, end_month) > now:  # el mes en curso (o futuro) no está completo
            break
        out.append((year, month))
        year, month = end_year, end_month
    return out


def profile(now: _dt.datetime | None = None) -> SeasonProfile:
    now = now or _dt.datetime.now()
    with session_scope() as db:
        complete = _complete_months(db, now)
        if not complete:
            return SeasonProfile([_empty(m) for m in range(1, 13)], 0, 0.0,
                                 ["Todavía no hay un mes completo de ventas para comparar."])
        start = _month_start(*complete[0])
        end = _month_start(*_next_month(*complete[-1]))
        movements = revenue_movements(start, end)
        rows = db.query(func.strftime("%Y-%m", movements.c.date), func.sum(movements.c.revenue)).group_by(
            func.strftime("%Y-%m", movements.c.date)).all()
        by_month = {key: float(total or 0.0) for key, total in rows}

        per_calendar: dict[int, list[float]] = defaultdict(list)
        for year, month in complete:
            per_calendar[month].append(by_month.get(f"{year:04d}-{month:02d}", 0.0))
        averages = {m: sum(v) / len(v) for m, v in per_calendar.items()}
        normal = sum(averages.values()) / len(averages)
        total_year = sum(averages.values())

        stats = []
        flags_allowed = len(complete) >= MIN_MONTHS_FOR_FLAGS and normal > 0
        for month in range(1, 13):
            if month not in averages:
                stats.append(_empty(month))
                continue
            index = averages[month] / normal * 100 if normal > 0 else None
            kind = classify(index) if flags_allowed and index is not None else "normal"
            top = _top_categories(db, [(y, m) for y, m in complete if m == month]) if kind == "fuerte" else ()
            stats.append(MonthStat(
                month, MONTHS_ES[month - 1], averages[month], len(per_calendar[month]),
                averages[month] / total_year * 100 if total_year > 0 else None, index, kind, top,
            ))

    notes = []
    if len(complete) < 12:
        notes.append(f"Solo hay {len(complete)} meses completos de historia: todavía no se ven todas las temporadas.")
    if any(s.has_data and s.occurrences == 1 for s in stats) and len(complete) >= 12:
        notes.append("Algunos meses se han visto una sola vez: una temporada vista una vez puede ser casualidad.")
    if not flags_allowed:
        notes.append(f"Con menos de {MIN_MONTHS_FOR_FLAGS} meses de historia no se marcan temporadas fuertes ni flojas.")
    return SeasonProfile(stats, len(complete), normal, notes)


def classify(index: float) -> str:
    """"fuerte" desde `PEAK_INDEX`, "flojo" hasta `LOW_INDEX` (ambos incluidos), "normal" entre los dos."""
    return "fuerte" if index >= PEAK_INDEX else "flojo" if index <= LOW_INDEX else "normal"


def _empty(month: int) -> MonthStat:
    return MonthStat(month, MONTHS_ES[month - 1], None, 0, None, None)


def _top_categories(db, occurrences: list[tuple[int, int]], limit: int = 3) -> tuple[tuple[str, float], ...]:
    totals: dict[str, float] = defaultdict(float)
    for year, month in occurrences:
        movements = product_movements(_month_start(year, month), _month_start(*_next_month(year, month)), include_refunds=False)
        rows = (
            db.query(func.coalesce(Category.name, "SIN CATEGORÍA"), func.sum(movements.c.revenue))
            .select_from(movements)
            .join(Product, movements.c.product_id == Product.id)
            .outerjoin(Category, Product.category_id == Category.id)
            .group_by(Category.name)
            .all()
        )
        for name, value in rows:
            totals[name] += float(value or 0.0)
    whole = sum(totals.values())
    if whole <= 0:
        return ()
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])[:limit]
    return tuple((name, value / whole * 100) for name, value in ranked)


def upcoming_peak(now: _dt.datetime | None = None, days: int = HEADS_UP_DAYS) -> MonthStat | None:
    """La temporada fuerte que está en curso o empieza en los próximos `days` días, para preparar el inventario."""
    now = now or _dt.datetime.now()
    seasons = profile(now)
    horizon = now + _dt.timedelta(days=days)
    for stat in sorted(seasons.peaks, key=lambda m: m.month):
        for year in (now.year, now.year + 1):
            start = _month_start(year, stat.month)
            end = _month_start(*_next_month(year, stat.month))
            if end > now and start <= horizon:
                return stat
    return None
