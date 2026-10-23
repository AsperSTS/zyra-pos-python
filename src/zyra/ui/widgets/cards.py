"""Tarjetas, insignias, estados vacíos y piezas del dashboard."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    DANGER,
    DANGER_BG,
    ICON_LG,
    ICON_MD,
    INFO,
    INFO_BG,
    INK,
    INK_700,
    LIME,
    NEUTRAL_100,
    NEUTRAL_400,
    NEUTRAL_500,
    SPACE,
    SUCCESS,
    SUCCESS_BG,
    TEXT_CAPTION,
    WARNING,
    WARNING_BG,
)
from zyra.core.formatting import fmt_delta
from zyra.ui.helpers import shadow
from zyra.ui.icons import pixmap


class _FittedNumber(QLabel):
    """Cifra grande que se achica sola para no salirse de su tarjeta.

    En una pantalla de 1280 px las tarjetas miden ~210 px y `$108,788.50`
    con 26 px no cabe: se veía cortada a media cifra. En vez de recortar el
    número (que sería mentir), baja el tamaño de letra hasta que entra.
    """

    MAX_PX = 26
    MIN_PX = 15

    def __init__(self, text: str = "", color: str = INK, parent=None):
        super().__init__(text, parent)
        self._color = color
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumHeight(self.MAX_PX + 4)
        self._apply(self.MAX_PX)

    def setText(self, text: str) -> None:  # noqa: N802 - API de Qt
        super().setText(text)
        self._fit()

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        self._fit()

    def _apply(self, pixels: int) -> None:
        # Por hoja de estilos, no por `setFont`: la hoja global gana sobre la
        # fuente puesta en código, y la cifra se quedaba en 26 px.
        self.setStyleSheet(f"font-size:{pixels}px; font-weight:600; color:{self._color};")

    def _fit(self) -> None:
        available = self.width()
        if available <= 0 or not self.text():
            return
        font = QFont(self.font())
        elegido = self.MIN_PX
        for size in range(self.MAX_PX, self.MIN_PX - 1, -1):
            font.setPixelSize(size)
            if QFontMetrics(font).horizontalAdvance(self.text()) <= available:
                elegido = size
                break
        self._apply(elegido)


class ElidedLabel(QLabel):
    """Texto de una línea que termina en "…" cuando no cabe."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self._full = text
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text: str) -> None:  # noqa: N802 - API de Qt
        self._full = text
        self.setToolTip(text)
        super().setText(text)
        self._elide()

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        if not self._full:
            return
        metrics = QFontMetrics(self.font())
        super().setText(metrics.elidedText(self._full, Qt.ElideRight, max(20, self.width())))


class Card(QFrame):
    """Superficie elevada. El estilo lo pone el QSS por `objectName`."""

    def __init__(self, parent=None, elevated: bool = True, hero: bool = False):
        super().__init__(parent)
        self.setObjectName("ZyraCardHero" if hero else "ZyraCard")
        if elevated:
            shadow(self, 18, "#0000000d")


class IconBadge(QLabel):
    """Ícono dentro de un cuadrito redondeado de color tenue.

    Es el recurso de las referencias de dashboard: ancla visualmente cada
    tarjeta y deja que el ojo la identifique sin leer el título.
    """

    TONES = {
        "neutral": (NEUTRAL_100, INK),
        "lime": (LIME, INK),
        "dark": (INK_700, LIME),
        "success": (SUCCESS_BG, SUCCESS),
        "warning": (WARNING_BG, WARNING),
        "danger": (DANGER_BG, DANGER),
        "info": (INFO_BG, INFO),
    }

    def __init__(self, icon_name: str, tone: str = "neutral", size: int = 40, parent=None):
        super().__init__(parent)
        background, color = self.TONES.get(tone, self.TONES["neutral"])
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setPixmap(pixmap(icon_name, ICON_MD if size < 48 else ICON_LG, color))
        self.setStyleSheet(f"background:{background}; border-radius:{size // 3}px;")
        # Decorativo: el título de la tarjeta ya dice lo que es.
        self.setAccessibleName("")


class SectionCard(Card):
    """Tarjeta con título, subtítulo opcional y espacio para acciones."""

    def __init__(self, title: str = "", subtitle: str = "", icon: str = "", parent=None, *, compact: bool = False):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        # `compact` para tarjetas que comparten una pantalla baja: menos aire alrededor.
        margin, gap = (SPACE[4], SPACE[2]) if compact else (SPACE[5], SPACE[3])
        self._layout.setContentsMargins(margin, margin, margin, margin)
        self._layout.setSpacing(gap)
        self._header = None
        self.title_label: QLabel | None = None

        if title:
            header = QHBoxLayout()
            header.setSpacing(SPACE[3])
            if icon:
                header.addWidget(IconBadge(icon, "neutral", 36))

            column = QVBoxLayout()
            column.setSpacing(0)
            heading = QLabel(title)
            heading.setProperty("role", "section")
            self.title_label = heading
            column.addWidget(heading)
            if subtitle:
                caption = QLabel(subtitle)
                caption.setProperty("role", "caption")
                caption.setWordWrap(True)
                column.addWidget(caption)
            header.addLayout(column, 1)
            self._header = header
            self._layout.addLayout(header)

    def content_layout(self) -> QVBoxLayout:
        return self._layout

    def header_layout(self) -> QHBoxLayout | None:
        """Para colgar acciones a la derecha del título."""
        return self._header


class DeltaPill(QLabel):
    """Cambio contra el período anterior: `▲ 12%`, `▼ 3%`.

    **No depende sólo del color**: lleva flecha y signo, porque un cajero con
    daltonismo no distingue rojo de verde.
    """

    def __init__(self, change_pct: float | None, on_dark: bool = False, inverse: bool = False, parent=None):
        super().__init__(parent)
        self.set_change(change_pct, on_dark, inverse)

    def set_change(self, change_pct: float | None, on_dark: bool = False, inverse: bool = False) -> None:
        if change_pct is None:
            self.setVisible(False)
            return
        # No mostrar una ventana independiente al construir la insignia:
        # el layout todavía puede no haberle asignado padre.
        if self.parentWidget() is not None:
            self.setVisible(True)
        # `inverse`: para gastos, subir es malo.
        good = (change_pct >= 0) != inverse
        arrow = "▲" if change_pct >= 0 else "▼"
        text = f"{arrow} {fmt_delta(change_pct).lstrip('+-')}"
        if abs(change_pct) < 0.5:
            text = "= 0%"
        self.setText(text)
        if on_dark:
            background, color = (LIME, INK) if good else ("#FDECE4", DANGER)
        else:
            background, color = (SUCCESS_BG, SUCCESS) if good else (DANGER_BG, DANGER)
        self.setStyleSheet(
            f"background:{background}; color:{color}; border-radius:10px;"
            f" padding:2px 8px; font-size:{TEXT_CAPTION}px; font-weight:600;"
        )
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)


class KPICard(Card):
    """Métrica destacada: ícono, título, valor grande y tendencia.

    `hero=True` la pinta en carbón. Va **una sola por pantalla**: si todo
    destaca, nada destaca.
    """

    def __init__(
        self,
        title: str,
        value: str,
        icon: str = "",
        accent: str = "",
        subtitle: str = "",
        trend: float | None = None,
        hero: bool = False,
        tone: str = "neutral",
        inverse_trend: bool = False,
        parent=None,
        *,
        period: str = "",
        description: str = "",
    ):
        super().__init__(parent, hero=hero)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        # 150, no 190: seis tarjetas de 190 no caben en 1040 px (Reportes a
        # 1280). La cifra se achica y el título termina en "…" si hace falta.
        self.setMinimumWidth(150)
        # Cifra de 26 px + título + pie: ~110 px de contenido. Antes 128/144 px
        # obligaban a Reportes y Dashboard a ser más altos que una laptop.
        self.setMinimumHeight(120 if period else 112)
        self.setAccessibleName(f"{title}: {value}")
        self.setAccessibleDescription(description)
        if description:
            self.setToolTip(description)

        layout = QVBoxLayout(self)
        # Márgenes y separación justos: con 16/8 px la cifra, el indicador y el pie
        # se encimaban en una tarjeta de 120 px (las mide tests/test_debug_layout).
        layout.setContentsMargins(SPACE[5], SPACE[3], SPACE[5], SPACE[3])
        layout.setSpacing(SPACE[1])

        header = QHBoxLayout()
        header.setSpacing(SPACE[2])
        self.title_label = ElidedLabel(title)
        self.title_label.setStyleSheet(
            f"font-size:13px; color:{'#C9CCD3' if hero else NEUTRAL_500};"
        )
        self.title_label.setToolTip(title)
        header.addWidget(self.title_label, 1)
        if icon and not period:
            header.addWidget(IconBadge(icon, "dark" if hero else tone, 34))
        layout.addLayout(header)

        if period:
            self.period_label = ElidedLabel(period)
            self.period_label.setStyleSheet(
                f"font-size:{TEXT_CAPTION}px; color:{'#C9CCD3' if hero else NEUTRAL_500};"
            )
            self.period_label.setAccessibleName(description or period)
            layout.addWidget(self.period_label)

        self._value_color = "#FFFFFF" if hero else (accent or INK)
        self.value_label = _FittedNumber(str(value), self._value_color)
        layout.addWidget(self.value_label)

        footer = QHBoxLayout()
        footer.setSpacing(SPACE[2])
        if trend is not None:
            footer.addWidget(DeltaPill(trend, on_dark=hero, inverse=inverse_trend))
        if subtitle:
            self.subtitle_label = ElidedLabel(subtitle)
            self.subtitle_label.setStyleSheet(
                f"font-size:{TEXT_CAPTION}px; color:{'#A9ADB6' if hero else NEUTRAL_500};"
            )
            self.subtitle_label.setToolTip(subtitle)
            footer.addWidget(self.subtitle_label, 1)
        else:
            footer.addStretch()
        layout.addLayout(footer)

    def set_value(self, value: str) -> None:
        self.value_label.setText(str(value))
        self.setAccessibleName(f"{self.title_label._full}: {value}")


class StatChip(QFrame):
    """Par etiqueta/valor en una píldora."""

    def __init__(self, label: str, value: str, tone: str = "neutral", icon: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("ZyraPanel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[3], SPACE[2], SPACE[4], SPACE[2])
        layout.setSpacing(SPACE[3])

        if icon:
            tone_map = {"danger": "danger", "success": "success", "warning": "warning"}
            layout.addWidget(IconBadge(icon, tone_map.get(tone, "neutral"), 32))

        column = QVBoxLayout()
        column.setSpacing(0)
        text = QLabel(label)
        text.setProperty("role", "caption")
        self.value_label = QLabel(value)
        color = {"danger": DANGER, "success": SUCCESS, "warning": WARNING}.get(tone, INK)
        self.value_label.setStyleSheet(f"font-size:16px; font-weight:600; color:{color};")
        column.addWidget(text)
        column.addWidget(self.value_label)
        layout.addLayout(column)


class Badge(QLabel):
    """Etiqueta de estado: AGOTADO, STOCK BAJO, VENCIDO."""

    def __init__(self, text: str, tone: str = "neutral", parent=None):
        super().__init__(text, parent)
        self.setProperty("badge", tone)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)


class EmptyState(QWidget):
    """Qué mostrar cuando no hay datos.

    Una tabla vacía sin explicación se lee como un error de la app. Esto dice
    qué pasó y qué hacer.
    """

    #: Debajo de esta altura se oculta el ícono grande: en una tarjeta baja, el
    #: mensaje y la ayuda importan más, y el ícono hacía que se encimaran.
    ICON_MIN_HEIGHT = 140

    def __init__(self, icon: str, title: str, hint: str = "", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)
        layout.setSpacing(SPACE[2])

        self._badge = QLabel()
        self._badge.setAlignment(Qt.AlignCenter)
        self._badge.setFixedSize(56, 56)
        self._badge.setPixmap(pixmap(icon, 28, NEUTRAL_500))
        self._badge.setStyleSheet(f"background:{NEUTRAL_100}; border-radius:28px;")
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self._badge)
        row.addStretch()
        layout.addLayout(row)

        self.title_label = QLabel(title)
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setStyleSheet(f"font-size:15px; font-weight:600; color:{INK};")
        layout.addWidget(self.title_label)

        self.hint_label = QLabel(hint, self)
        self.hint_label.setAlignment(Qt.AlignCenter)
        self.hint_label.setWordWrap(True)
        self.hint_label.setMaximumWidth(360)
        self.hint_label.setProperty("role", "caption")
        self.hint_label.setVisible(bool(hint))
        hint_row = QHBoxLayout()
        hint_row.addStretch()
        hint_row.addWidget(self.hint_label)
        hint_row.addStretch()
        layout.addLayout(hint_row)

    def resizeEvent(self, event):  # noqa: N802 - API de Qt
        super().resizeEvent(event)
        self._badge.setVisible(self.height() >= self.ICON_MIN_HEIGHT)


class SegmentedControl(QFrame):
    """Selector de opciones exclusivas en píldora: Hoy · Semana · Mes · Año.

    Pocas opciones siempre visibles (Hick): con cuatro períodos, un combo
    escondería lo que hoy se ve de un vistazo y costaría dos clics en vez de
    uno.
    """

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], current: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for key, text in options:
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setAccessibleName(text)
            self._group.addButton(button)
            self._buttons[key] = button
            layout.addWidget(button)
            button.clicked.connect(lambda _checked=False, k=key: self._select(k))

        self.set_current(current or options[0][0])

    def _select(self, key: str) -> None:
        self._current = key
        self.changed.emit(key)

    def set_current(self, key: str) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)
            self._current = key

    def current(self) -> str:
        return self._current


class AlertRow(QFrame):
    """Una alerta del dashboard: ícono de severidad, texto y botón de acción.

    El botón va **debajo** del texto: al lado, en una columna angosta, dejaba
    el detalle en cuatro renglones de dos palabras.
    """

    action = Signal(str)

    SEVERITY = {
        "urgente": ("alerta", "danger"),
        "atencion": ("alerta", "warning"),
        "info": ("info", "info"),
    }

    def __init__(self, title: str, detail: str, severity: str, target: str = "", action_label: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("ZyraSoft")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE[3], SPACE[3], SPACE[3], SPACE[3])
        layout.setSpacing(SPACE[3])

        icon_name, tone = self.SEVERITY.get(severity, ("info", "info"))
        layout.addWidget(IconBadge(icon_name, tone, 36), 0, Qt.AlignTop)

        column = QVBoxLayout()
        column.setSpacing(2)
        heading = QLabel(title)
        heading.setWordWrap(True)
        heading.setStyleSheet(f"font-size:14px; font-weight:600; color:{INK};")
        column.addWidget(heading)
        if detail:
            body = QLabel(detail)
            body.setWordWrap(True)
            body.setProperty("role", "caption")
            column.addWidget(body)

        if target and action_label:
            from zyra.ui.widgets.buttons import Button

            button = Button(action_label, "flecha_derecha", variant="secondary", size="sm")
            button.setLayoutDirection(Qt.RightToLeft)
            button.clicked.connect(lambda: self.action.emit(target))
            actions = QHBoxLayout()
            actions.setContentsMargins(0, SPACE[1], 0, 0)
            actions.addWidget(button)
            actions.addStretch()
            column.addLayout(actions)

        layout.addLayout(column, 1)


def scroll_list(spacing: int = SPACE[2]) -> tuple[QScrollArea, QVBoxLayout]:
    """Lista vertical con desplazamiento propio: en una pantalla baja se recorre, no se aprieta.

    Devuelve el área (para añadirla a la tarjeta) y el layout donde van los renglones.
    """
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setMinimumHeight(60)
    scroll.setWidget(host)
    return scroll, layout


class ShareRow(QWidget):
    """Barra horizontal con etiqueta y porcentaje.

    Reemplaza a la dona de categorías: comparar largos de barra es mucho más
    preciso que comparar ángulos, y las etiquetas no se enciman.
    """

    def __init__(self, label: str, value_text: str, pct: float | None, tone: str = "dark", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE[1])

        top = QHBoxLayout()
        name = ElidedLabel(label)
        name.setStyleSheet(f"font-size:13px; color:{INK};")
        top.addWidget(name, 1)
        value = QLabel(value_text)
        value.setStyleSheet(f"font-size:13px; color:{INK};")
        top.addWidget(value)
        pct_label = QLabel(f"{pct:.0f}%" if pct is not None else "")
        pct_label.setVisible(pct is not None)
        pct_label.setFixedWidth(40)
        pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pct_label.setProperty("role", "caption")
        top.addWidget(pct_label)
        layout.addLayout(top)

        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(int(round(pct * 10)) if pct is not None else 0)
        bar.setVisible(pct is not None)
        bar.setTextVisible(False)
        if tone != "dark":
            bar.setProperty("tone", tone)
        bar.setAccessibleName(f"{label}: {pct:.0f} por ciento" if pct is not None else label)
        layout.addWidget(bar)


def icon_label(name: str, size: int = ICON_MD, color: str = NEUTRAL_400) -> QLabel:
    """Ícono suelto en un QLabel."""
    widget = QLabel()
    widget.setPixmap(pixmap(name, size, color))
    widget.setFixedSize(QSize(size, size))
    return widget
