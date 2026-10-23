"""Consultas fuera de la interfaz con una sola petición pendiente y sesión validada."""
from __future__ import annotations

from threading import Event

from loguru import logger
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from zyra.services import auth_service


class RefreshSignals(QObject):
    finished = Signal(object, object, bool)


class RefreshJob(QRunnable):
    def __init__(self, fetch, actor, event):
        super().__init__()
        self.fetch, self.actor, self.event = fetch, actor, event
        self.signals = RefreshSignals()

    @Slot()
    def run(self):
        data, failure = None, None
        try:
            if not self.event.is_set():
                if self.actor is None or auth_service.current() != self.actor or auth_service.is_expired():
                    raise auth_service.PermissionDenied("Sesión finalizada")
                data = self.fetch()
                if auth_service.current() != self.actor or auth_service.is_expired():
                    raise auth_service.PermissionDenied("Sesión finalizada")
        except Exception as exc:
            failure = exc
        self.signals.finished.emit(data, failure, self.event.is_set())


class DataRefreshController(QObject):
    ready = Signal(object)
    failed = Signal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self._job = None
        self._pending = None
        self._event = Event()
        parent.destroyed.connect(lambda _object=None, event=self._event: event.set())

    @property
    def busy(self):
        return self._job is not None

    def request(self, fetch):
        request = (fetch, auth_service.current())
        if self.busy:
            self._event.set()
            self._pending = request
        else:
            self._start(request)

    def _start(self, request):
        self._event.clear()
        self._job = RefreshJob(*request, self._event)
        self._job.signals.finished.connect(self._finish)
        QThreadPool.globalInstance().start(self._job)

    def cancel(self):
        self._event.set()
        self._pending = None

    @Slot(object, object, bool)
    def _finish(self, data, failure, cancelled):
        actor = self._job.actor
        self._job = None
        pending, self._pending = self._pending, None
        if pending is not None:
            self._start(pending)
            return
        if cancelled or self._event.is_set():
            return
        denied = auth_service.current() != actor or auth_service.is_expired()
        if denied or failure is not None:
            if failure is not None and not isinstance(failure, auth_service.PermissionDenied):
                logger.error("Falló una consulta de análisis: {}", type(failure).__name__)
            self.failed.emit(denied or isinstance(failure, auth_service.PermissionDenied))
        else:
            self.ready.emit(data)
