"""Formato de moneda, cantidades y rangos de fecha."""

from __future__ import annotations

import datetime as _dt


def fmt_money(value: float | int | None, symbol: str = "$") -> str:
    return f"{symbol}{(value or 0):,.2f}"


def fmt_qty(value: float | int | None) -> str:
    return str(int(value or 0))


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
    if hour < 18:
        return "Buenas tardes"
    return "Buenas noches"
