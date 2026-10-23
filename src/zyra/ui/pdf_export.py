"""Exportación en trabajador; la interfaz sólo recibe progreso y resultado."""

from __future__ import annotations

import threading
from pathlib import Path

from loguru import logger
from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtWidgets import QFileDialog, QProgressDialog

from zyra.services import audit_service, business_report_service
from zyra.ui.helpers import error, inform


class ExportSignals(QObject):
    progress = Signal(int, str)
    done = Signal(str)
    failed = Signal(str)
    cancelled = Signal()


class ExportJob(QRunnable):
    def __init__(self, window, group, destination, actor, cancel_event):
        super().__init__()
        self.window, self.group, self.destination, self.actor = window, group, destination, actor
        self.cancel_event = cancel_event
        self.signals = ExportSignals()

    @Slot()
    def run(self):
        captured = False
        try:
            if self.cancel_event.is_set():
                raise business_report_service.ExportCancelled()
            self.signals.progress.emit(10, "Capturando instantánea")
            snapshot = business_report_service.capture(self.window, group=self.group, expected_session=self.actor)
            captured = True
            path = business_report_service.export_pdf(snapshot, self.destination,
                cancelled=self.cancel_event.is_set, progress=self.signals.progress.emit)
            self.signals.done.emit(str(path))
        except business_report_service.ExportCancelled:
            if not captured:
                audit_service.record("reporte.pdf.exportar", user_id=self.actor.user_id,
                                     user_name=f"Usuario #{self.actor.user_id}", detail="cancelado antes de capturar")
            self.signals.cancelled.emit()
        except Exception:
            if not captured:
                audit_service.record("reporte.pdf.exportar", user_id=self.actor.user_id,
                                     user_name=f"Usuario #{self.actor.user_id}", detail="fallo de captura")
            logger.exception("Falló la exportación PDF")
            self.signals.failed.emit("No se pudo guardar el PDF. El archivo anterior se conserva.")


class PdfExportController(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self._job = None
        self._progress = None
        self._cancel_event = threading.Event()
        # La señal no captura al QWidget; sigue funcionando durante su destrucción.
        parent.destroyed.connect(lambda _object=None, event=self._cancel_event: event.set())

    def save(self, window, group=None):
        if self._job is not None or window is None:
            return
        try:
            actor = business_report_service.require_export()
        except Exception:
            error(self.parent(), "Sin acceso", "Inicia sesión con permiso para consultar Reportes.")
            return
        name = f"Zyra-reporte-{window.end:%Y-%m-%d}.pdf"
        filename, _filter = QFileDialog.getSaveFileName(self.parent(), "Guardar reporte del negocio", name, "PDF (*.pdf)")
        if not filename:
            return
        destination = Path(filename)
        if destination.suffix.lower() != ".pdf":
            destination = destination.with_suffix(".pdf")
        self._cancel_event.clear()
        self._progress = QProgressDialog("Preparando reporte", "Cancelar", 0, 100, self.parent())
        self._progress.setWindowTitle("Reporte PDF")
        self._progress.setWindowModality(Qt.WindowModal)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._progress.canceled.connect(self.cancel)
        self._progress.setMinimumDuration(0)
        self._progress.show()
        job = ExportJob(window, group, destination, actor, self._cancel_event)
        job.signals.progress.connect(self._on_progress)
        job.signals.done.connect(self._on_done)
        job.signals.failed.connect(self._on_failed)
        job.signals.cancelled.connect(self._finish)
        self._job = job
        QThreadPool.globalInstance().start(job)

    @Slot()
    def cancel(self):
        self._cancel_event.set()

    @Slot(int, str)
    def _on_progress(self, percent, message):
        if self._progress is not None:
            self._progress.setLabelText(message)
            self._progress.setValue(percent)

    @Slot()
    def _finish(self):
        self._job = None
        if self._progress is not None:
            self._progress.close()
            self._progress.deleteLater()
            self._progress = None

    @Slot(str)
    def _on_done(self, path):
        self._finish()
        if not self._cancel_event.is_set():
            inform(self.parent(), "Reporte guardado", f"PDF guardado en {path}")

    @Slot(str)
    def _on_failed(self, message):
        self._finish()
        if not self._cancel_event.is_set():
            error(self.parent(), "No se pudo exportar", message)
