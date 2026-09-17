"""Diálogos modales."""

from zyra.ui.dialogs.abono import AbonoDialog
from zyra.ui.dialogs.cash import (
    CashMovementDialog,
    CloseRegisterDialog,
    OpenRegisterDialog,
)
from zyra.ui.dialogs.credit import CreditDialog, ScheduleDialog
from zyra.ui.dialogs.login import LoginDialog
from zyra.ui.dialogs.payment import PaymentDialog
from zyra.ui.dialogs.product import ProductDialog
from zyra.ui.dialogs.quick_product import QuickProductDialog
from zyra.ui.dialogs.quick_tools import ChangeCalculatorDialog, DaySalesDialog
from zyra.ui.dialogs.stock_entry import StockEntryDialog

__all__ = [
    "OpenRegisterDialog",
    "CloseRegisterDialog",
    "CashMovementDialog",
    "CreditDialog",
    "ScheduleDialog",
    "PaymentDialog",
    "ProductDialog",
    "AbonoDialog",
    "QuickProductDialog",
    "DaySalesDialog",
    "ChangeCalculatorDialog",
    "LoginDialog",
    "StockEntryDialog",
]
