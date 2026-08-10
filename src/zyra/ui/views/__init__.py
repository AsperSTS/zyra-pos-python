"""Vistas principales, una por sección del sidebar."""

from zyra.ui.views.dashboard import DashboardView
from zyra.ui.views.expenses import ExpensesView
from zyra.ui.views.insights import InsightsView
from zyra.ui.views.inventory import InventoryView
from zyra.ui.views.loans import LoansView
from zyra.ui.views.pos import POSView
from zyra.ui.views.reports import ReportsView

__all__ = [
    "POSView",
    "DashboardView",
    "InsightsView",
    "InventoryView",
    "LoansView",
    "ReportsView",
    "ExpensesView",
]
