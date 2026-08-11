"""Vistas principales, una por sección del sidebar."""

from zyra.ui.views.cash import CashView
from zyra.ui.views.dashboard import DashboardView
from zyra.ui.views.expenses import ExpensesView
from zyra.ui.views.insights import InsightsView
from zyra.ui.views.inventory import InventoryView
from zyra.ui.views.loans import LoansView
from zyra.ui.views.pos import POSView
from zyra.ui.views.reports import ReportsView
from zyra.ui.views.settings import SettingsView

__all__ = [
    "POSView",
    "CashView",
    "DashboardView",
    "InsightsView",
    "InventoryView",
    "LoansView",
    "ReportsView",
    "ExpensesView",
    "SettingsView",
]
