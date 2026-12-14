"""Importar desde Eleventa: elegir el archivo, importar a una base nueva, revisar la conciliación y, si cuadra, usarla.

El panel (`ImportEleventaPanel`) es el mismo en dos lugares: la ventana de Ajustes → Respaldos y el asistente de primer
arranque. La importación corre en un hilo aparte para que la ventana no se congele (un archivo grande tarda).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QPlainTextEdit, QProgressBar, QPushButton, QVBoxLayout, QWidget

from zyra.config.theme import DANGER, SPACE, SUCCESS
from zyra.services import import_service
from zyra.services.import_service import ImportError_, ImportResult
from zyra.ui.helpers import confirm, error, inform, label
from zyra.ui.widgets import FormInput, PrimaryButton, SecondaryButton

INTRO = (
    "Seleccione el archivo PDVDATA.FDB de Eleventa. El original no se modifica. Zyra copia los productos, las existencias, "
    "las ventas y los cortes de caja, y se asegura de que todo coincida antes de usarlos. No requiere instalar nada más."
)


class _Worker(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, source: Path):
        super().__init__()
        self.source = source

    def run(self) -> None:
        try:
            self.done.emit(import_service.import_eleventa(self.source))
        except ImportError_ as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # que nada escape del hilo
            self.failed.emit(f"Error inesperado: {exc}")


class ImportEleventaPanel(QWidget):
    """Archivo → importar → conciliación. No decide qué hacer con el resultado: avisa con `result_ready`."""

    result_ready = Signal(object)  # ImportResult
    busy_changed = Signal(bool)

    def __init__(self, intro: str | None = INTRO, parent=None):
        super().__init__(parent)
        self.result: ImportResult | None = None
        self._thread: QThread | None = None
        self._worker: _Worker | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE[3])
        if intro:
            text = label(intro, role="subtitle")
            text.setWordWrap(True)
            layout.addWidget(text)

        pick = QHBoxLayout()
        self.inp_file = FormInput("Archivo PDVDATA.FDB")
        self.inp_file.setReadOnly(True)
        self.btn_pick = SecondaryButton("Seleccionar archivo…")
        self.btn_pick.clicked.connect(self._pick)
        pick.addWidget(self.inp_file, 1)
        pick.addWidget(self.btn_pick)
        layout.addLayout(pick)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)  # indeterminada: no se sabe cuánto falta
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.lbl_result = label("", role="section")
        self.lbl_result.setWordWrap(True)
        layout.addWidget(self.lbl_result)
        self.lbl_summary = label("", role="subtitle")
        self.lbl_summary.setWordWrap(True)
        layout.addWidget(self.lbl_summary)
        # Los detalles técnicos (controles, huella del archivo) quedan a un clic: son para quien da soporte, no para el cajero.
        self.btn_details = QPushButton("Ver detalles técnicos")
        self.btn_details.setCheckable(True)
        self.btn_details.setFlat(True)
        self.btn_details.setVisible(False)
        self.btn_details.toggled.connect(self._toggle_details)
        layout.addWidget(self.btn_details, 0, Qt.AlignLeft)
        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setVisible(False)
        layout.addWidget(self.txt_report, 1)

        self.btn_import = PrimaryButton("Importar")
        self.btn_import.setEnabled(False)
        self.btn_import.clicked.connect(self.start)
        layout.addWidget(self.btn_import)

    def _pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Seleccionar PDVDATA.FDB", "", "Base de Eleventa (*.FDB *.fdb)")
        if path:
            self.set_source(Path(path))

    def set_source(self, path: Path) -> None:
        self.inp_file.setText(str(path))
        self.btn_import.setVisible(True)
        self.btn_import.setEnabled(True)
        self.result = None
        self.lbl_result.setText("")
        self.lbl_summary.setText("")
        self.btn_details.setVisible(False)
        self.btn_details.setChecked(False)
        self.txt_report.setVisible(False)

    def _toggle_details(self, shown: bool) -> None:
        self.txt_report.setVisible(shown)
        self.btn_details.setText("Ocultar detalles técnicos" if shown else "Ver detalles técnicos")

    def start(self) -> None:
        source = Path(self.inp_file.text())
        self._busy(True)
        self._thread = QThread(self)
        self._worker = _Worker(source)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._thread.start()

    def _busy(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        self.btn_import.setEnabled(not busy and bool(self.inp_file.text()))
        self.btn_pick.setEnabled(not busy)
        self.busy_changed.emit(busy)

    def _finish_thread(self) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
        self._busy(False)

    def _on_done(self, result: ImportResult) -> None:
        self._finish_thread()
        self.result = result
        # Ya se copió: volver a pulsar "Importar" no aporta nada. Solo vuelve a aparecer al elegir otro archivo.
        self.btn_import.setVisible(False)
        self.lbl_result.setText(result.headline)
        self.lbl_result.setStyleSheet(f"color:{SUCCESS if result.ok else DANGER};")
        self.lbl_summary.setText(result.summary)
        self.txt_report.setPlainText(result.report.text() + ("\n\n" + result.summary_text if result.summary_text else ""))
        self.btn_details.setVisible(True)
        # Con diferencias el reporte se muestra de una vez: ahí sí hay algo que revisar.
        self.btn_details.setChecked(not result.ok)
        self.result_ready.emit(result)

    def _on_failed(self, message: str) -> None:
        self._finish_thread()
        self.result = None
        self.lbl_result.setText("No se pudo copiar la información.")
        self.lbl_summary.setText("")
        self.lbl_result.setStyleSheet(f"color:{DANGER};")
        error(self, "No se pudo importar", message)
        self.result_ready.emit(None)


class ImportEleventaDialog(QDialog):
    """Ventana de Ajustes → Respaldos: importa y, si la conciliación cuadra, ofrece usar la base importada."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Importar desde Eleventa")
        self.setMinimumSize(640, 460)
        self.adopted = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE[5], SPACE[4], SPACE[5], SPACE[4])
        layout.setSpacing(SPACE[3])
        layout.addWidget(label("Importar desde Eleventa", role="title"))
        self.panel = ImportEleventaPanel()
        self.panel.result_ready.connect(self._on_result)
        self.panel.busy_changed.connect(lambda busy: self.btn_close.setEnabled(not busy))
        layout.addWidget(self.panel, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.btn_close = SecondaryButton("Cerrar")
        self.btn_close.clicked.connect(self.reject)
        self.btn_use = PrimaryButton("Usar esta información")
        self.btn_use.setVisible(False)
        self.btn_use.clicked.connect(self._use)
        buttons.addWidget(self.btn_close)
        buttons.addWidget(self.btn_use)
        layout.addLayout(buttons)

        # Los nombres de siempre, para quien (pruebas, otras pantallas) los use directamente.
        self.inp_file, self.btn_import, self.btn_pick = self.panel.inp_file, self.panel.btn_import, self.panel.btn_pick
        self.lbl_result, self.txt_report, self.progress = self.panel.lbl_result, self.panel.txt_report, self.panel.progress
        self.lbl_summary, self.btn_details = self.panel.lbl_summary, self.panel.btn_details

    @property
    def result(self) -> ImportResult | None:
        return self.panel.result

    @result.setter
    def result(self, value: ImportResult | None) -> None:
        self.panel.result = value

    def set_source(self, path: Path) -> None:
        self.btn_use.setVisible(False)
        self.panel.set_source(path)

    def start(self) -> None:
        self.panel.start()

    def _on_done(self, result: ImportResult) -> None:
        self.panel._on_done(result)

    def _on_failed(self, message: str) -> None:
        self.panel._on_failed(message)

    def _on_result(self, result: ImportResult | None) -> None:
        self.btn_use.setVisible(result is not None)
        self.btn_use.setEnabled(result is not None and result.ok)  # con diferencias no se ofrece usarla: primero se revisa

    def _use(self) -> None:
        if self.result is None:
            return
        if not confirm(
            self,
            "Usar la información de Eleventa",
            "Esto REEMPLAZA la información actual de Zyra por la que viene de Eleventa.\n"
            "Antes se guarda una copia de seguridad de lo que hay ahora.\n\n¿Desea continuar?",
            dangerous=True,
        ):
            return
        try:
            import_service.adopt(self.result.path)
        except ImportError_ as exc:
            error(self, "No se pudo usar la información", str(exc))
            return
        self.adopted = True
        inform(self, "Información importada", "Listo. Cierre y vuelva a abrir Zyra para trabajar con los datos de Eleventa.")
        self.accept()
