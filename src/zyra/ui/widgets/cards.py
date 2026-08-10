"""Tarjetas y contenedores."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    COLOR_TEXT_MUTED,
    DANGER,
    SPACE,
    SUCCESS,
    TEXT_CAPTION,
    TEXT_MICRO,
)
from zyra.ui.helpers import shadow


class Card(QFrame):
    """Superficie elevada. El estilo lo pone el QSS por `objectName`."""

    def __init__(self, parent=None, elevated: bool = True):
        super().__init__(parent)
        self.setObjectName("ZyraCard")
        if elevated:
            shadow(self, 16, "#00000012")


class SectionCard(Card):
    """Tarjeta con título y una zona de contenido."""

    def __init__(self, title: str = "", subtitle: str = "", parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[5])
        self._layout.setSpacing(SPACE[3])

        if title:
            header = QHBoxLayout()
            header.setSpacing(SPACE[2])

            column = QVBoxLayout()
            column.setSpacing(1)
            label = QLabel(title)
            label.setProperty("role", "section")
            column.addWidget(label)
            if subtitle:
                caption = QLabel(subtitle)
                caption.setProperty("role", "caption")
                column.addWidget(caption)
            header.addLayout(column)
            header.addStretch()
            self._header = header
            self._layout.addLayout(header)

    def content_layout(self) -> QVBoxLayout:
        return self._layout

    def header_layout(self) -> QHBoxLayout | None:
        """Para colgar acciones a la derecha del título."""
        return getattr(self, "_header", None)


class KPICard(Card):
    """Métrica destacada: valor grande, contexto pequeño."""

    def __init__(
        self,
        title: str,
        value: str,
        icon: str = "",
        accent: str = "",
        subtitle: str = "",
        trend: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setMinimumWidth(180)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[1])

        header = QHBoxLayout()
        header.setSpacing(SPACE[2])
        if icon:
            icon_label = QLabel(icon)
            icon_label.setStyleSheet("font-size:18px;")
            header.addWidget(icon_label)
        title_label = QLabel(title.upper())
        title_label.setProperty("role", "overline")
        header.addWidget(title_label, 1)
        layout.addLayout(header)

        self.value_label = QLabel(str(value))
        self.value_label.setProperty("role", "metric")
        if accent:
            self.value_label.setStyleSheet(f"color:{accent};")
        layout.addWidget(self.value_label)

        footer = QHBoxLayout()
        footer.setSpacing(SPACE[2])
        if subtitle:
            sub = QLabel(subtitle)
            sub.setProperty("role", "caption")
            footer.addWidget(sub)
        if trend is not None:
            arrow = "↑" if trend >= 0 else "↓"
            color = SUCCESS if trend >= 0 else DANGER
            trend_label = QLabel(f"{arrow} {abs(trend):.0f}%")
            trend_label.setStyleSheet(
                f"color:{color}; font-size:{TEXT_CAPTION}px; font-weight:700;"
            )
            footer.addWidget(trend_label)
        footer.addStretch()
        layout.addLayout(footer)

        # Franja de acento arriba, sin pintar un borde completo.
        if accent:
            self.setStyleSheet(
                f"#ZyraCard {{ border-top: 3px solid {accent}; }}"
            )


class StatChip(QFrame):
    """Par etiqueta/valor en una píldora."""

    def __init__(self, label: str, value: str, tone: str = "neutral", parent=None):
        super().__init__(parent)
        self.setObjectName("ZyraPanel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[3], SPACE[2], SPACE[3], SPACE[2])
        layout.setSpacing(SPACE[3])

        text = QLabel(label)
        text.setProperty("role", "caption")
        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size:15px; font-weight:700;")
        if tone == "danger":
            self.value_label.setStyleSheet(
                f"font-size:15px; font-weight:700; color:{DANGER};"
            )
        elif tone == "success":
            self.value_label.setStyleSheet(
                f"font-size:15px; font-weight:700; color:{SUCCESS};"
            )

        layout.addWidget(text)
        layout.addStretch()
        layout.addWidget(self.value_label)


class Badge(QLabel):
    """Etiqueta de estado: AGOTADO, STOCK BAJO, PRECIO PROGRAMADO."""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text.upper(), parent)
        self.setProperty("badge", tone)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)


class EmptyState(QWidget):
    """Qué mostrar cuando no hay datos.

    Una tabla vacía sin explicación se lee como un error de la app. Esto dice
    qué pasó y qué hacer.
    """

    def __init__(self, icon: str, title: str, hint: str = "", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(SPACE[2])

        icon_label = QLabel(icon)
        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setStyleSheet("font-size:40px;")
        layout.addWidget(icon_label)

        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet(
            f"font-size:15px; font-weight:600; color:{COLOR_TEXT_MUTED};"
        )
        layout.addWidget(title_label)

        if hint:
            hint_label = QLabel(hint)
            hint_label.setAlignment(Qt.AlignCenter)
            hint_label.setWordWrap(True)
            hint_label.setStyleSheet(
                f"font-size:{TEXT_MICRO + 2}px; color:{COLOR_TEXT_MUTED};"
            )
            layout.addWidget(hint_label)
