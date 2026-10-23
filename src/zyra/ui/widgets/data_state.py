"""Contenido financiero oculto hasta cargar una instantánea válida."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QProgressBar, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from zyra.config.theme import SPACE
from zyra.ui.helpers import label
from zyra.ui.widgets.buttons import SecondaryButton
from zyra.ui.widgets.inputs import StyledCombo


class DataState(QStackedWidget):
    retry = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(SPACE[3])
        self.empty_label = label("Sin ventas ni devoluciones en el período seleccionado.", role="caption")
        self.empty_label.setWordWrap(True)
        self.empty_label.hide()
        self.content_layout.addWidget(self.empty_label)
        self.addWidget(self.content)
        self.message_page = QWidget()
        layout = QVBoxLayout(self.message_page)
        layout.setContentsMargins(SPACE[4], SPACE[4], SPACE[4], SPACE[4])
        layout.addStretch()
        self.title_label = label("", role="title")
        self.detail_label = label("", role="subtitle")
        for widget in (self.title_label, self.detail_label):
            widget.setWordWrap(True)
            widget.setAlignment(Qt.AlignCenter)
            layout.addWidget(widget)
        # Barra de espera: no dice cuánto falta, pero muestra que la pantalla sigue trabajando (y que no se trabó).
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setMaximumWidth(320)
        layout.addWidget(self.progress, 0, Qt.AlignCenter)
        self.retry_button = SecondaryButton("Reintentar", "reportes")
        self.retry_button.clicked.connect(self.retry)
        layout.addWidget(self.retry_button, 0, Qt.AlignCenter)
        layout.addStretch()
        self.addWidget(self.message_page)
        self.show_loading()

    def show_loading(self, message: str = "Preparando el resumen") -> None:
        self.state = "loading"
        self.title_label.setText(f"{message}…")
        self.detail_label.setText("Un momento, estamos reuniendo la información. Puede tardar unos segundos.")
        self.progress.show()
        self.retry_button.hide()
        self.setCurrentWidget(self.message_page)
        self.setAccessibleDescription("Cargando cifras del período seleccionado")
        # Pintar sin processEvents(): no permite reentrar al servicio.
        self.repaint()

    def show_error(self, *, denied: bool = False) -> None:
        self.state = "error"
        self.progress.hide()
        self.title_label.setText("Acceso no disponible" if denied else "No se pudieron actualizar las cifras")
        self.detail_label.setText(
            "Inicie sesión con los permisos necesarios para consultar esta pantalla." if denied else
            "Las cifras anteriores están ocultas. Puede intentarlo de nuevo.")
        self.retry_button.setVisible(not denied)
        self.setCurrentWidget(self.message_page)
        self.setAccessibleDescription(self.title_label.text() + ". " + self.detail_label.text())

    def prepare_content(self) -> None:
        # Tras consultar, dar geometría a los lienzos antes de dibujarlos.
        # No procesar eventos ni repintar hasta terminar la instantánea.
        self.setCurrentWidget(self.content)
        self.content_layout.activate()

    def show_content(self, *, empty: bool = False) -> None:
        self.state = "empty" if empty else "ready"
        self.empty_label.setVisible(empty)
        self.setCurrentWidget(self.content)
        self.setAccessibleDescription("Sin movimientos en el período" if empty else "Cifras actualizadas")


def metric_period(window) -> str:
    """Fechas compactas visibles; el corte completo se anuncia por accesibilidad."""
    return f"{window.start:%d/%m/%y} — {window.end:%d/%m/%y}"


def metric_description(window, definition: str) -> str:
    return (f"{definition} Período {window.label}: desde {window.start:%d/%m/%Y %H:%M} "
            f"hasta {window.end:%d/%m/%Y %H:%M}, fin excluido.")


GUIDE_ENTRIES = [
    (
        "Ventas",
        "El dinero que entró por lo que se vendió, ya descontadas las devoluciones.",
        "Si se vendieron $1,000 y el cliente devolvió $100, las ventas son $900. Incluye lo vendido a fiado, aunque todavía no se cobre.",
    ),
    (
        "Utilidad estimada",
        "Lo que le queda al negocio de cada venta después de pagar lo que costó la mercancía.",
        "Si vendió un producto en $20 y le costó $12, la utilidad es $8. Los gastos del negocio (renta, luz, sueldos) no se restan aquí: se ven aparte.",
    ),
    (
        "Resultado después de gastos",
        "La utilidad menos los gastos que se registraron en el mismo período.",
        "Si la utilidad fue de $5,000 y los gastos de $3,000, el resultado es de $2,000. No es el dinero que hay en la caja: es una medida de si el negocio gana o pierde.",
    ),
    (
        "Dinero en la caja",
        "Solo el efectivo: lo que se abrió, lo que se cobró, lo que entró y salió y las devoluciones.",
        "Una venta a fiado no suma efectivo hasta que el cliente la paga. Para saber cuánto debe haber en el cajón, vaya a la pantalla Caja.",
    ),
    (
        "Crecimiento (el porcentaje con flecha)",
        "Compara este período contra el anterior del mismo tamaño: este mes contra el mes pasado, este año contra el año pasado.",
        "Solo se muestra cuando el período anterior está completo. Si el negocio empezó a registrar ventas a mitad del año pasado, no se compara: sería injusto contra meses sin registro.",
    ),
    (
        "Existencias",
        "Cuánta mercancía hay hoy, no cuánta había en el pasado.",
        "Las existencias se muestran con la fecha de la consulta. Si no se capturó el costo de un producto, su utilidad se marca como desconocida en lugar de inventar una cifra.",
    ),
]


def financial_guide(parent=None) -> QWidget:
    """Qué significa cada cifra, explicado en grande y con un ejemplo, para quien no es contador."""
    scroll = QScrollArea(parent)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.NoFrame)
    scroll.setAccessibleName("Cómo leer las cifras del negocio")
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(SPACE[2], SPACE[2], SPACE[2], SPACE[2])
    layout.setSpacing(SPACE[4])
    intro = label("Qué significa cada cifra del resumen", role="title")
    intro.setWordWrap(True)
    layout.addWidget(intro)
    for title, meaning, example in GUIDE_ENTRIES:
        from zyra.ui.widgets.cards import Card

        card = Card(elevated=False)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        inner.setSpacing(SPACE[2])
        heading = label(title, role="section")
        heading.setStyleSheet("font-size:18px; font-weight:600;")
        what = label(meaning, role="subtitle")
        what.setStyleSheet("font-size:15px;")
        sample = label("Ejemplo: " + example, role="caption")
        sample.setStyleSheet("font-size:14px;")
        for widget in (what, sample):
            widget.setWordWrap(True)
            widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
        for widget in (heading, what, sample):
            inner.addWidget(widget)
        layout.addWidget(card)
    layout.addStretch()
    scroll.setWidget(page)
    return scroll
