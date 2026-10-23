"""Widgets reutilizables, agrupados por tipo."""

from zyra.ui.widgets.buttons import (
    BigActionButton,
    Button,
    ChipButton,
    DangerButton,
    GhostButton,
    IconButton,
    NavButton,
    PrimaryButton,
    SecondaryButton,
)
from zyra.ui.widgets.cards import (
    AlertRow,
    Badge,
    Card,
    DeltaPill,
    ElidedLabel,
    EmptyState,
    IconBadge,
    KPICard,
    SectionCard,
    SegmentedControl,
    ShareRow,
    StatChip,
    icon_label,
    scroll_list,
)
from zyra.ui.widgets.charts import MplCanvas
from zyra.ui.widgets.delegates import DRAW_ROLE, ActionsDelegate, BadgeDelegate, RowAction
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
    "DRAW_ROLE",
    "ActionsDelegate",
    "BadgeDelegate",
    "RowAction",
    # botones
    "Button",
    "PrimaryButton",
    "SecondaryButton",
    "GhostButton",
    "DangerButton",
    "IconButton",
    "BigActionButton",
    "ChipButton",
    "NavButton",
    # tarjetas
    "Card",
    "SectionCard",
    "scroll_list",
    "KPICard",
    "StatChip",
    "Badge",
    "EmptyState",
    "AlertRow",
    "DeltaPill",
    "ElidedLabel",
    "IconBadge",
    "SegmentedControl",
    "ShareRow",
    "icon_label",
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
