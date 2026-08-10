"""Utilidades transversales sin dependencia de Qt ni de la base de datos."""

from zyra.core.formatting import fmt_money, fmt_qty, today_range
from zyra.core.logging import setup_logging

__all__ = ["setup_logging", "fmt_money", "fmt_qty", "today_range"]
