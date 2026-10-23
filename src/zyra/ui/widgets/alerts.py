"""Avisos desplegables: lectura y navegación son acciones independientes."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from zyra.config.theme import (
    INK,
    NEUTRAL_50,
    NEUTRAL_200,
    NEUTRAL_500,
    SPACE,
    STATUS_RED,
    STATUS_RED_BG,
    STATUS_YELLOW,
    STATUS_YELLOW_BG,
    SUCCESS,
    SUCCESS_BG,
)
from zyra.services.dashboard_service import Alert
from zyra.ui.widgets.buttons import Button

# La clasificación no depende sólo del color. Los avisos informativos requieren
# revisión, aunque no sean urgentes.
LEVELS = {
    "urgente": (0, "Urgente", STATUS_RED, STATUS_RED_BG),
    "atencion": (1, "Revisar", STATUS_YELLOW, STATUS_YELLOW_BG),
    "info": (1, "Revisar", STATUS_YELLOW, STATUS_YELLOW_BG),
    "bueno": (2, "En orden", SUCCESS, SUCCESS_BG),
}


def _wrapped(text: str, parent: QWidget) -> QLabel:
    result = QLabel(text, parent)
    result.setTextFormat(Qt.PlainText)
    result.setWordWrap(True)
    result.setMinimumWidth(0)
    result.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return result


class AlertHeader(QAbstractButton):
    """Cabecera completa pulsable, con texto ajustable y foco de teclado."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[3], SPACE[2], SPACE[3], SPACE[2])
        layout.setSpacing(SPACE[1])
        top = QHBoxLayout()
        self.level = QLabel(self)
        self.level.setObjectName("AlertLevel")
        top.addWidget(self.level, 0, Qt.AlignLeft)
        top.addStretch()
        self.chevron = QLabel("▸", self)
        self.chevron.setStyleSheet(f"color:{NEUTRAL_500};font-size:16px;")
        top.addWidget(self.chevron)
        layout.addLayout(top)
        self.title = _wrapped("", self)
        self.title.setStyleSheet(f"color:{INK};font-size:13px;font-weight:600;")
        layout.addWidget(self.title)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self._describe)

    def set_alert(self, alert: Alert) -> None:
        _, level, ink, background = LEVELS.get(alert.severity, LEVELS["info"])
        self.level.setText(level)
        self.level.setStyleSheet(
            f"QLabel#AlertLevel {{color:{ink};background:{background};"
            "border-radius:6px;padding:3px 8px;font-size:11px;font-weight:600;}"
        )
        self.title.setText(alert.title)
        self.setAccessibleName(f"{level}: {alert.title}")
        self._describe(self.isChecked())
        self.updateGeometry()

    def _describe(self, expanded: bool) -> None:
        self.chevron.setText("▾" if expanded else "▸")
        self.setAccessibleDescription(
            "Detalle abierto. Pulse para contraer." if expanded
            else "Detalle cerrado. Pulse para desplegar."
        )

    def sizeHint(self) -> QSize:
        return QSize(0, self.heightForWidth(max(100, self.width())))

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 44)

    def heightForWidth(self, width: int) -> int:
        return max(44, self.layout().totalHeightForWidth(width))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(NEUTRAL_50 if self.isChecked() or self.underMouse() else "#FFFFFF"))
        painter.setPen(QPen(QColor(INK if self.hasFocus() else NEUTRAL_200), 2 if self.hasFocus() else 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)


class AlertItem(QWidget):
    action = Signal(str)

    def __init__(self, alert: Alert, parent: QWidget):
        super().__init__(parent)
        self.alert = alert
        self.setMinimumWidth(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE[1])
        self.header = AlertHeader(self)
        layout.addWidget(self.header)
        self.details = QWidget(self)
        body = QVBoxLayout(self.details)
        body.setContentsMargins(SPACE[3], SPACE[1], SPACE[3], SPACE[2])
        body.setSpacing(SPACE[2])
        self.explanation = _wrapped("", self.details)
        self.explanation.setStyleSheet(f"color:{NEUTRAL_500};font-size:13px;")
        body.addWidget(self.explanation)
        self.action_button = Button("", "flecha_derecha", variant="secondary", size="sm")
        self.action_button.clicked.connect(lambda: self.action.emit(self.alert.target))
        body.addWidget(self.action_button, 0, Qt.AlignLeft)
        layout.addWidget(self.details)
        self.header.toggled.connect(self.details.setVisible)
        self.details.hide()
        self.set_alert(alert)

    def set_alert(self, alert: Alert) -> None:
        self.alert = alert
        self.header.set_alert(alert)
        self.explanation.setText(alert.detail)
        self.action_button.setText(alert.action_label)
        self.action_button.setAccessibleName(f"{alert.action_label}: {alert.title}")
        self.action_button.setVisible(bool(alert.target and alert.action_label))


class AlertList(QScrollArea):
    """Scroll limitado a los avisos; conserva filas, foco y posición al refrescar."""

    action = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("AttentionList")
        self.setAccessibleName("Avisos actuales del negocio")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMinimumSize(0, 0)
        self.setStyleSheet("QScrollArea#AttentionList {background:transparent;border:0;}")
        content = QWidget()
        content.setObjectName("AttentionContent")
        content.setStyleSheet("QWidget#AttentionContent {background:transparent;}")
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(0, 0, SPACE[1], 0)
        self._layout.setSpacing(SPACE[2])
        self._layout.addStretch()
        self.setWidget(content)
        self.items: dict[str, AlertItem] = {}
        self._restore_timer = QTimer(self)
        self._restore_timer.setSingleShot(True)
        self._restore_timer.timeout.connect(self._restore_scroll)
        self._scroll_position = 0

    def set_alerts(self, alerts: list[Alert]) -> None:
        # Validar antes de modificar la vista: las claves identifican cada aviso.
        keys = {alert.key for alert in alerts}
        if len(keys) != len(alerts):
            raise ValueError("Las claves de los avisos deben ser únicas.")
        self._scroll_position = self.verticalScrollBar().value()
        for key in set(self.items) - keys:
            item = self.items.pop(key)
            self._layout.removeWidget(item)
            item.hide()
            item.deleteLater()
        ordered = sorted(alerts, key=lambda alert: LEVELS.get(alert.severity, LEVELS["info"])[0])
        controls: list[QWidget] = []
        for index, alert in enumerate(ordered):
            item = self.items.get(alert.key)
            if item is None:
                item = AlertItem(alert, self.widget())
                item.action.connect(self.action)
                self.items[alert.key] = item
            else:
                if item.alert != alert:
                    item.set_alert(alert)
            if self._layout.indexOf(item) != index:
                self._layout.removeWidget(item)
                self._layout.insertWidget(index, item)
            controls.extend((item.header, item.action_button))
        for previous, following in zip(controls, controls[1:], strict=False):
            QWidget.setTabOrder(previous, following)
        # Las medidas nuevas se resuelven en el siguiente ciclo de Qt.
        self._restore_timer.start(0)

    def _restore_scroll(self) -> None:
        self.verticalScrollBar().setValue(self._scroll_position)
