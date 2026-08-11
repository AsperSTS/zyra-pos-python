"""Widgets reutilizables, agrupados por tipo."""

from zyra.ui.widgets.buttons import (
    BigActionButton,
    Button,
    DangerButton,
    GhostButton,
    IconButton,
    NavButton,
    PrimaryButton,
    SecondaryButton,
)
from zyra.ui.widgets.cards import (
    Badge,
    Card,
    EmptyState,
    KPICard,
    SectionCard,
    StatChip,
)
from zyra.ui.widgets.charts import MplCanvas
from zyra.ui.widgets.inputs import (
    FormInput,
    MoneyInput,
    PinInput,
    ScanLineEdit,
    SearchLineEdit,
    StyledCombo,
    SuggestingLineEdit,
    UpperCombo,
    UpperLineEdit,
)
from zyra.ui.widgets.shortcut_bar import ShortcutBar, ShortcutChip
from zyra.ui.widgets.tables import StyledTable, TableWithEmptyState

__all__ = [
    # botones
    "Button",
    "PrimaryButton",
    "SecondaryButton",
    "GhostButton",
    "DangerButton",
    "IconButton",
    "BigActionButton",
    "NavButton",
    # tarjetas
    "Card",
    "SectionCard",
    "KPICard",
    "StatChip",
    "Badge",
    "EmptyState",
    # entradas
    "FormInput",
    "UpperLineEdit",
    "SuggestingLineEdit",
    "MoneyInput",
    "SearchLineEdit",
    "ScanLineEdit",
    "PinInput",
    "StyledCombo",
    "UpperCombo",
    # atajos
    "ShortcutBar",
    "ShortcutChip",
    # tablas
    "StyledTable",
    "TableWithEmptyState",
    # gráficas
    "MplCanvas",
]
