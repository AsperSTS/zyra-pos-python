"""Diálogos modales."""

from zyra.ui.dialogs.abono import AbonoDialog
from zyra.ui.dialogs.cash import (
    CashMovementDialog,
    CloseRegisterDialog,
    OpenRegisterDialog,
)
from zyra.ui.dialogs.discount import DiscountDialog
from zyra.ui.dialogs.credit import CreditDialog, ScheduleDialog
from zyra.ui.dialogs.import_eleventa import ImportEleventaDialog
from zyra.ui.dialogs.login import LoginDialog
from zyra.ui.dialogs.onboarding import OnboardingDialog
from zyra.ui.dialogs.payment import PaymentDialog
from zyra.ui.dialogs.print_codes import PrintCodesDialog
from zyra.ui.dialogs.product import ProductDialog
from zyra.ui.dialogs.product_picker import ProductPickerDialog
from zyra.ui.dialogs.quick_product import QuickProductDialog
from zyra.ui.dialogs.quick_tools import ChangeCalculatorDialog, DaySalesDialog
from zyra.ui.dialogs.recover_pin import RecoverPinDialog
from zyra.ui.dialogs.refund import RefundDialog
from zyra.ui.dialogs.seasons import SeasonsDialog
from zyra.ui.dialogs.stock_entry import StockEntryDialog

__all__ = [
    "ProductPickerDialog",
    "SeasonsDialog",
    "ImportEleventaDialog",
    "DiscountDialog",
    "OpenRegisterDialog",
    "CloseRegisterDialog",
    "CashMovementDialog",
    "CreditDialog",
    "ScheduleDialog",
    "PaymentDialog",
    "ProductDialog",
    "PrintCodesDialog",
    "AbonoDialog",
    "QuickProductDialog",
    "DaySalesDialog",
    "ChangeCalculatorDialog",
    "LoginDialog",
    "OnboardingDialog",
    "RecoverPinDialog",
    "RefundDialog",
    "StockEntryDialog",
]
