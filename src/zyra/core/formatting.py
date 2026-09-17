"""Formato de dinero, cantidades, porcentajes y fechas.

**Las fechas se formatean en español a mano, sin `locale`.** `strftime("%A")`
depende del idioma configurado en el sistema operativo: en la Mac de desarrollo
salía "Thursday 17 de september", mezclando idiomas, y en Windows varía según
cómo se instaló. Un POS no puede depender de eso para decir qué día es.
"""

from __future__ import annotations

import datetime as _dt

DAYS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
DAYS_SHORT_ES = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
MONTHS_ES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
MONTHS_SHORT_ES = (
    "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
)


# ── Dinero ───────────────────────────────────────────────────────────────


def fmt_money(value: float | int | None, symbol: str = "$") -> str:
    """`$1,234.50`. Los negativos llevan el signo antes del símbolo: `-$20.00`."""
    amount = float(value or 0)
    sign = "-" if amount < 0 else ""
    return f"{sign}{symbol}{abs(amount):,.2f}"


def fmt_money_short(value: float | int | None, symbol: str = "$") -> str:
    """`$1.2k`, `$34k`, `$1.5M`. Para ejes de gráficas y tarjetas angostas.

    Nunca para un total que se va a cobrar o a contar: ahí va `fmt_money`.
    """
    amount = float(value or 0)
    sign = "-" if amount < 0 else ""
    amount = abs(amount)
    if amount >= 1_000_000:
        return f"{sign}{symbol}{amount / 1_000_000:.1f}M"
    if amount >= 10_000:
        return f"{sign}{symbol}{amount / 1_000:.0f}k"
    if amount >= 1_000:
        return f"{sign}{symbol}{amount / 1_000:.1f}k"
    return f"{sign}{symbol}{amount:,.0f}"


# ── Cantidades ───────────────────────────────────────────────────────────


def fmt_qty(value: float | int | None) -> str:
    """Cantidad sin decimales de sobra: `3`, `1.5`, `0.25`.

    Antes era `str(int(valor))`, que truncaba: una venta de 1.5 kg a granel
    aparecía como "1" en el inventario y en el ticket.
    """
    amount = float(value or 0)
    if amount == int(amount):
        return f"{int(amount):,}"
    return f"{amount:,.3f}".rstrip("0").rstrip(".")


def fmt_percent(value: float | None, decimals: int = 0) -> str:
    return f"{float(value or 0):.{decimals}f}%"


def fmt_delta(value: float | None) -> str:
    """Cambio porcentual con signo: `+12%`, `-3%`, `0%`."""
    amount = float(value or 0)
    if abs(amount) < 0.5:
        return "0%"
    return f"{amount:+.0f}%"


def pct_change(current: float, previous: float) -> float | None:
    """Cambio porcentual, o None cuando no hay contra qué comparar.

    None en vez de 0 o 100: si ayer no se vendió nada, "subiste 100%" es una
    mentira y "0%" también. Lo honesto es no enseñar tendencia.
    """
    if not previous:
        return None
    return (current - previous) / previous * 100


# ── Fechas ───────────────────────────────────────────────────────────────


def fmt_date_long(day: _dt.date | None = None) -> str:
    """`jueves 17 de septiembre de 2026`."""
    day = day or _dt.date.today()
    return (
        f"{DAYS_ES[day.weekday()]} {day.day} de {MONTHS_ES[day.month - 1]} "
        f"de {day.year}"
    )


def fmt_date_short(day: _dt.date | _dt.datetime) -> str:
    """`17 sep`."""
    return f"{day.day} {MONTHS_SHORT_ES[day.month - 1]}"


def fmt_datetime(moment: _dt.datetime | None) -> str:
    """`17/09/2026 14:05`, o `—` si no hay fecha."""
    if moment is None:
        return "—"
    return moment.strftime("%d/%m/%Y %H:%M")


def fmt_relative(moment: _dt.datetime | None, now: _dt.datetime | None = None) -> str:
    """`hace 5 min`, `hace 3 h`, `ayer`, `hace 4 días`, o la fecha.

    Para listas de actividad, donde "hace 5 min" se lee de un vistazo y
    "17/09/2026 14:05" obliga a hacer la cuenta.
    """
    if moment is None:
        return "—"
    now = now or _dt.datetime.now()
    delta = now - moment
    seconds = delta.total_seconds()
    if seconds < 0:
        return fmt_datetime(moment)
    if seconds < 60:
        return "hace un momento"
    if seconds < 3600:
        return f"hace {int(seconds // 60)} min"
    if moment.date() == now.date():
        return f"hace {int(seconds // 3600)} h"
    if moment.date() == now.date() - _dt.timedelta(days=1):
        return f"ayer {moment:%H:%M}"
    if delta.days < 7:
        return f"hace {delta.days} días"
    return fmt_date_short(moment)


def today_range() -> tuple[_dt.datetime, _dt.datetime]:
    """Inicio y fin del día de hoy, para filtros de SQLAlchemy."""
    return day_range(_dt.date.today())


def day_range(day: _dt.date) -> tuple[_dt.datetime, _dt.datetime]:
    return (
        _dt.datetime.combine(day, _dt.time.min),
        _dt.datetime.combine(day, _dt.time.max),
    )


def greeting_for(now: _dt.datetime | None = None) -> str:
    hour = (now or _dt.datetime.now()).hour
    if hour < 12:
        return "Buenos días"
    if hour < 19:
        return "Buenas tardes"
    return "Buenas noches"
