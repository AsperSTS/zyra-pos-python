"""Períodos locales compartidos: inicio incluido, fin excluido."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from zyra.core.serialization import Serializable

PERIOD_LABELS = {"hoy": "Hoy", "semana": "Semana", "mes": "Mes", "anio": "Año"}
PREVIOUS_LABELS = {
    "hoy": "vs. ayer a esta hora",
    "semana": "vs. la semana pasada",
    "mes": "vs. el mes pasado",
    "anio": "vs. el año pasado",
}


@dataclass(frozen=True)
class PeriodWindow(Serializable):
    key: str
    label: str
    start: dt.datetime
    end: dt.datetime
    previous_start: dt.datetime
    previous_end: dt.datetime
    comparison_label: str


def local_now(now: dt.datetime | None = None) -> dt.datetime:
    value = now if now is not None else dt.datetime.now()
    if not isinstance(value, dt.datetime) or value.tzinfo is not None:
        raise ValueError("La fecha debe ser una hora local sin zona horaria.")
    return value


def window_for(period: str, now: dt.datetime | None = None) -> PeriodWindow:
    now = local_now(now)
    if not isinstance(period, str) or period not in PERIOD_LABELS:
        raise ValueError("Elija un período válido: hoy, semana, mes o año.")
    today = now.date()
    if period == "semana":
        start = dt.datetime.combine(today - dt.timedelta(days=today.weekday()), dt.time.min)
        previous_start = start - dt.timedelta(days=7)
    elif period == "mes":
        start = dt.datetime.combine(today.replace(day=1), dt.time.min)
        previous_month = start.date() - dt.timedelta(days=1)
        previous_start = dt.datetime.combine(previous_month.replace(day=1), dt.time.min)
    elif period == "anio":
        start = dt.datetime(today.year, 1, 1)
        previous_start = dt.datetime(today.year - 1, 1, 1)
    else:
        start = dt.datetime.combine(today, dt.time.min)
        previous_start = start - dt.timedelta(days=1)
    # Un mes/año anterior más corto nunca invade el período actual.
    previous_end = min(previous_start + (now - start), start)
    return PeriodWindow(
        period,
        PERIOD_LABELS[period],
        start,
        now,
        previous_start,
        previous_end,
        PREVIOUS_LABELS[period],
    )


def date_window(
    date_from: dt.date,
    date_to: dt.date,
    *,
    now: dt.datetime | None = None,
    calendar_period: str | None = None,
) -> PeriodWindow:
    now = local_now(now)
    if type(date_from) is not dt.date or type(date_to) is not dt.date:
        raise ValueError("Elija fechas válidas para el reporte.")
    date_from, date_to = sorted((date_from, date_to))
    if calendar_period is not None:
        calendar = window_for(calendar_period, now)
        if (date_from, date_to) != (calendar.start.date(), now.date()):
            raise ValueError("Las fechas no corresponden al período elegido.")
        return calendar
    start = dt.datetime.combine(date_from, dt.time.min)
    end = min(dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time.min), now)
    end = max(start, end)  # Un rango futuro es vacío, no incluye datos futuros.
    days = (date_to - date_from).days + 1
    previous_start = start - dt.timedelta(days=days)
    return PeriodWindow(
        "rango",
        f"{days} días",
        start,
        end,
        previous_start,
        min(start, previous_start + (end - start)),
        "vs. tramo anterior de igual duración",
    )


def rolling_window(days: int, now: dt.datetime | None = None) -> PeriodWindow:
    if type(days) is not int or days not in (7, 30, 90, 365):
        raise ValueError("Elija un período de análisis válido.")
    now = local_now(now)
    return date_window(now.date() - dt.timedelta(days=days - 1), now.date(), now=now)
