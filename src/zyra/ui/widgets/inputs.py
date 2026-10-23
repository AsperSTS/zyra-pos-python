"""Campos de entrada.

Dos cosas específicas del dominio viven aquí:

- `UpperLineEdit`: convierte a mayúsculas mientras se escribe, porque el
  catálogo se guarda así y el usuario debe ver lo que va a quedar guardado.
- `ScanLineEdit`: distingue un código que llegó de un lector de barras de uno
  tecleado a mano. Ver su docstring.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QStringListModel, Qt, Signal
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import QComboBox, QCompleter, QLineEdit

from zyra.core.text import upper

#: Un lector de barras "teclea" un código completo en menos de 50 ms por
#: carácter. Una persona no baja de ~80 ms sostenidos.
SCANNER_MAX_INTERVAL_MS = 50
SCANNER_MIN_LENGTH = 6


class FormInput(QLineEdit):
    """Campo de formulario estándar."""

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)


class UpperLineEdit(QLineEdit):
    """Fuerza MAYÚSCULAS conservando la posición del cursor.

    Se hace en la vista además de en el servicio para que el usuario vea desde
    el principio cómo va a quedar guardado, en lugar de escribir en minúsculas
    y que "cambie solo" al guardar.
    """

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.textChanged.connect(self._force_upper)

    def _force_upper(self, text: str) -> None:
        uppercased = text.upper()
        if uppercased == text:
            return
        position = self.cursorPosition()
        self.blockSignals(True)
        self.setText(uppercased)
        self.setCursorPosition(position)
        self.blockSignals(False)


class SuggestingLineEdit(UpperLineEdit):
    """Campo con autocompletado sobre nombres que ya existen.

    Es lo que mantiene el catálogo homogéneo: al escribir "COCA" el cajero ve
    "COCA COLA 600ML" ya dado de alta, en vez de crear "COCA COLA 600 ML" como
    producto nuevo y partir las ventas en dos.
    """

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(placeholder, parent)
        self._model = QStringListModel([])
        completer = QCompleter(self._model, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        self.setCompleter(completer)

    def set_suggestions(self, values: list[str]) -> None:
        self._model.setStringList(values)


class MoneyInput(QLineEdit):
    """Campo numérico para montos, con validador."""

    def __init__(self, value: float | None = None, placeholder: str = "0.00", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty("role", "money")
        self.setAlignment(Qt.AlignRight)
        validator = QDoubleValidator(0.0, 9_999_999.0, 2, self)
        validator.setNotation(QDoubleValidator.StandardNotation)
        self.setValidator(validator)
        if value is not None:
            self.setText(f"{value:.2f}")

    def value(self, default: float = 0.0) -> float:
        """Nunca lanza: un campo vacío o a medio escribir vale `default`."""
        text = self.text().strip().replace(",", "").replace("$", "")
        try:
            return float(text)
        except ValueError:
            return default


class SearchLineEdit(QLineEdit):
    """Buscador con botón de limpiar."""

    def __init__(self, placeholder: str = "Buscar...", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)


class ScanLineEdit(UpperLineEdit):
    """Entrada de la caja: acepta lector de barras y tecleo humano.

    Un lector de barras se comporta como un teclado que escribe muy rápido y
    termina con Enter. Distinguirlo importa porque las dos entradas quieren
    cosas distintas:

    - **Escaneado** → agregar al carrito de inmediato, sin confirmación.
    - **Tecleado** → mostrar sugerencias mientras escribe, y agregar al Enter.

    Sin esta distinción, o el escáner dispara el menú de sugerencias en cada
    lectura, o el cajero no ve sugerencias al buscar por nombre.
    """

    scanned = Signal(str)  # llegó de un lector
    submitted = Signal(str)  # se tecleó y se dio Enter

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty("role", "scan")
        self._intervals: list[int] = []
        self._elapsed = None
        self.textChanged.connect(self._reset_if_empty)
        self.returnPressed.connect(self._on_return)

    def event(self, event) -> bool:
        # Algunos lectores terminan con Tab. El Tab humano conserva el cambio
        # de foco; sólo se consume si el texto completo parece un escaneo.
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Tab and self._looks_scanned():
            self._on_return()
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        import time

        if event.key() in (Qt.Key_Backspace, Qt.Key_Delete) or self.hasSelectedText():
            self._reset_timing()
        if event.text().isprintable() and not event.modifiers() & (
            Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier
        ):
            now = time.perf_counter() * 1000
            if self._elapsed is not None:
                interval = int(now - self._elapsed)
                if interval > SCANNER_MAX_INTERVAL_MS:
                    self._reset_timing()
                else:
                    self._intervals.append(interval)
            self._elapsed = now
        super().keyPressEvent(event)

    def _reset_timing(self) -> None:
        self._intervals.clear()
        self._elapsed = None

    def _reset_if_empty(self, text: str) -> None:
        if not text:
            self._reset_timing()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - API de Qt
        self._reset_timing()
        super().focusOutEvent(event)

    def _looks_scanned(self) -> bool:
        text = self.text().strip()
        if len(text) < SCANNER_MIN_LENGTH or len(self._intervals) < len(text) - 1:
            return False
        # Un código de barras nunca trae espacios. Sin esta regla, alguien que
        # teclea rápido "chile piquin" era tratado como lector y la app decía
        # "el código chile piquin no está registrado".
        if " " in text:
            return False
        # La mediana aguanta mejor la primera pausa (el cajero apunta el lector).
        ordered = sorted(self._intervals)
        median = ordered[len(ordered) // 2]
        return median <= SCANNER_MAX_INTERVAL_MS

    def _on_return(self) -> None:
        text = self.text().strip()
        scanned = self._looks_scanned()
        self._reset_timing()
        if not text:
            return
        if scanned:
            self.scanned.emit(text)
        else:
            self.submitted.emit(text)

    def reset(self) -> None:
        self.clear()
        self._reset_timing()
        self.setFocus()


class PinInput(QLineEdit):
    """Campo de PIN: 4 dígitos, ocultos, centrados."""

    completed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEchoMode(QLineEdit.Password)
        self.setMaxLength(4)
        self.setAlignment(Qt.AlignCenter)
        self.setProperty("role", "pin")
        self.setPlaceholderText("••••")
        self.textChanged.connect(self._check_complete)

    def _check_complete(self, text: str) -> None:
        # Sólo dígitos: en el teclado numérico de una caja es fácil colar otra
        # tecla y el error sería "PIN incorrecto" sin explicación.
        digits = "".join(c for c in text if c.isdigit())
        if digits != text:
            self.setText(digits)
            return
        if len(digits) == 4:
            self.completed.emit(digits)


class StyledCombo(QComboBox):
    def __init__(self, items: list[str] | None = None, min_width: int = 0, parent=None):
        super().__init__(parent)
        if min_width:
            self.setMinimumWidth(min_width)
        if items:
            self.addItems(items)

    def set_options(self, options: list[tuple], current=None) -> None:
        """Llena con pares (dato, texto) conservando la selección si se puede."""
        previous = self.currentData() if current is None else current
        self.blockSignals(True)
        self.clear()
        for data, label in options:
            self.addItem(label, data)
        if previous is not None:
            index = self.findData(previous)
            if index >= 0:
                self.setCurrentIndex(index)
        self.blockSignals(False)


class UpperCombo(StyledCombo):
    """Combo editable que fuerza mayúsculas: para capturar una categoría nueva."""

    def __init__(self, items: list[str] | None = None, parent=None):
        super().__init__(items, parent=parent)
        self.setEditable(True)
        self.lineEdit().textChanged.connect(self._force_upper)

    def _force_upper(self, text: str) -> None:
        uppercased = upper(text)
        if uppercased != text:
            editor = self.lineEdit()
            position = editor.cursorPosition()
            editor.blockSignals(True)
            editor.setText(uppercased)
            editor.setCursorPosition(position)
            editor.blockSignals(False)
