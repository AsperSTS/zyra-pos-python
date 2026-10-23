"""Cancelación, cola acotada y entrega de consultas al hilo de la interfaz."""
from __future__ import annotations

import threading
import time

import pytest
from PySide6.QtCore import QThread, QThreadPool, QTimer
from PySide6.QtWidgets import QWidget

from zyra.services import auth_service
from zyra.ui.data_refresh import DataRefreshController


def pump(qapp, predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        assert time.monotonic() < deadline
        qapp.processEvents()
        time.sleep(.005)
    qapp.processEvents()


@pytest.fixture()
def controller(as_admin, qapp):
    parent = QWidget()
    controller = DataRefreshController(parent)
    yield controller
    controller.cancel()
    QThreadPool.globalInstance().waitForDone(5000)
    parent.close()
    qapp.processEvents()


def test_consulta_no_bloquea_y_entrega_en_hilo_gui(controller, qapp):
    release = threading.Event()
    entered = threading.Event()
    results, threads, ticks = [], [], []
    timer = QTimer()
    timer.setInterval(5)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()

    def fetch():
        threads.append(QThread.currentThread())
        entered.set()
        assert release.wait(3)
        return 42

    controller.ready.connect(lambda result: results.append((result, QThread.currentThread())))
    controller.request(fetch)
    try:
        pump(qapp, lambda: entered.is_set() and len(ticks) >= 3)
        assert controller.busy
        assert not results
    finally:
        release.set()
        timer.stop()
    pump(qapp, lambda: not controller.busy)
    assert results == [(42, qapp.thread())]
    assert threads[0] != qapp.thread()


def test_solo_ultima_peticion_pendiente_se_ejecuta(controller, qapp):
    release = threading.Event()
    entered = threading.Event()
    calls, results = [], []

    def first():
        entered.set()
        assert release.wait(3)
        calls.append(1)
        return 1

    controller.ready.connect(results.append)
    controller.request(first)
    pump(qapp, entered.is_set)
    controller.request(lambda: calls.append(2) or 2)
    controller.request(lambda: calls.append(3) or 3)
    release.set()
    pump(qapp, lambda: not controller.busy)
    assert calls == [1, 3]
    assert results == [3]


@pytest.mark.parametrize("logout", [False, True])
def test_cancelar_o_cambiar_sesion_no_publica_datos(controller, qapp, logout):
    release = threading.Event()
    entered = threading.Event()
    results, failures = [], []

    def fetch():
        entered.set()
        assert release.wait(3)
        return "datos privados"

    controller.ready.connect(results.append)
    controller.failed.connect(failures.append)
    controller.request(fetch)
    pump(qapp, entered.is_set)
    if logout:
        auth_service.logout()
    else:
        controller.cancel()
    release.set()
    pump(qapp, lambda: not controller.busy)
    assert not results
    assert failures == ([True] if logout else [])


def test_cancelacion_despues_de_emitir_descarta_respuesta(controller, qapp):
    done = threading.Event()
    results = []
    controller.ready.connect(results.append)
    controller.request(lambda: done.set() or 42)
    assert done.wait(3)
    assert QThreadPool.globalInstance().waitForDone(3000)
    controller.cancel()  # La señal sigue en la cola de Qt.
    pump(qapp, lambda: not controller.busy)
    assert not results
