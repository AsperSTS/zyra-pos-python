"""Instantánea, autorización, cancelación y publicación atómica del PDF."""

from __future__ import annotations

import threading
import time

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QSignalSpy

from zyra.core.periods import window_for
from zyra.data.database import session_scope
from zyra.data.models import AuditEntry, Product
from zyra.services import auth_service, business_report_service, sales_service


@pytest.fixture()
def snapshot(caja):
    cart = sales_service.Cart()
    cart.add(caja.find_by_code("1001"), 2)
    sales_service.checkout(cart, "efectivo", 40)
    return business_report_service.capture(window_for("hoy"))


def test_captura_concilia_y_no_incluye_clientes(snapshot):
    assert snapshot.report.revenue.value == 40
    assert snapshot.report.profit.value == 16
    assert sum(r.net_revenue for r in snapshot.report.rows) == 40
    assert sum(p.revenue for p in snapshot.report.top_products) == 40
    assert business_report_service.BusinessReport.from_dict(snapshot.to_dict()) == snapshot
    assert not any("cliente" in n.detail.lower() for n in snapshot.notices)


def test_captura_conserva_inventario_y_avisos_de_la_misma_instantanea(caja, monkeypatch):
    original = business_report_service.category_shares

    def concurrent_write(db, start, end):
        with session_scope() as writer:
            writer.query(Product).update({Product.stock: 0})
        return original(db, start, end)

    monkeypatch.setattr(business_report_service, "category_shares", concurrent_write)
    report = business_report_service.capture(window_for("hoy"))
    assert not any("agotados" in n.title for n in report.notices)
    assert any("stock bajo" in n.title for n in report.notices)


def test_cajero_no_captura_ni_exporta(snapshot, tmp_path):
    auth_service.create_user("CAJERO", "7391")
    auth_service.login("CAJERO", "7391")
    with pytest.raises(auth_service.PermissionDenied):
        business_report_service.capture(window_for("hoy"))
    with pytest.raises(auth_service.PermissionDenied):
        business_report_service.export_pdf(snapshot, tmp_path / "report.pdf")
    assert not list(tmp_path.glob("*.pdf"))


def test_exporta_pdf_y_audita_sin_ruta(snapshot, qapp, tmp_path):
    path = tmp_path / "report.pdf"
    assert business_report_service.export_pdf(snapshot, path) == path
    assert path.read_bytes().startswith(b"%PDF-")
    assert path.stat().st_size > 1000
    assert not list(tmp_path.glob(".zyra-pdf-*"))
    with session_scope() as db:
        entry = db.query(AuditEntry).filter(AuditEntry.action == "reporte.pdf.exportar").one()
        assert "completado" in entry.detail
        assert str(path) not in entry.detail


@pytest.mark.parametrize("phase", ["initial", "render", "publish"])
def test_cancelar_conserva_destino_y_limpia_temporales(snapshot, qapp, tmp_path, phase):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"ANTERIOR")
    event = threading.Event()
    if phase == "initial":
        event.set()

    def progress(percent, message):
        if (phase == "render" and percent == 35) or (phase == "publish" and percent == 95):
            event.set()

    with pytest.raises(business_report_service.ExportCancelled):
        business_report_service.export_pdf(snapshot, path, cancelled=event.is_set, progress=progress)
    assert path.read_bytes() == b"ANTERIOR"
    assert not list(tmp_path.glob(".zyra-pdf-*"))


def test_fallo_de_render_conserva_destino(snapshot, tmp_path, monkeypatch):
    from zyra.ui import report_pdf

    def fail(snapshot, temporary, checkpoint):
        temporary.write_bytes(b"INCOMPLETO")
        raise OSError("Disco lleno")

    monkeypatch.setattr(report_pdf, "render_pdf", fail)
    path = tmp_path / "report.pdf"
    path.write_bytes(b"ANTERIOR")
    with pytest.raises(OSError):
        business_report_service.export_pdf(snapshot, path)
    assert path.read_bytes() == b"ANTERIOR"
    assert not list(tmp_path.glob(".zyra-pdf-*"))


def test_cerrar_sesion_antes_de_publicar_conserva_destino(snapshot, qapp, tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"ANTERIOR")

    def logout(percent, _message):
        if percent == 95:
            auth_service.logout()

    with pytest.raises(auth_service.PermissionDenied):
        business_report_service.export_pdf(snapshot, path, progress=logout)
    assert path.read_bytes() == b"ANTERIOR"
    assert not list(tmp_path.glob(".zyra-pdf-*"))


def test_trabajador_entrega_pdf_sin_compartir_sesion_sqlalchemy(snapshot, qapp, tmp_path):
    from zyra.ui.pdf_export import ExportJob

    job = ExportJob(snapshot.report.window, None, tmp_path / "worker.pdf",
                    auth_service.current(), threading.Event())
    done = QSignalSpy(job.signals.done)
    failed = QSignalSpy(job.signals.failed)
    QThreadPool.globalInstance().start(job)
    deadline = time.monotonic() + 10
    while done.count() == 0 and failed.count() == 0 and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert done.count() == 1
    assert failed.count() == 0
    assert (tmp_path / "worker.pdf").exists()
    assert QThreadPool.globalInstance().waitForDone(10000)


def test_fallo_de_publicacion_conserva_archivo(snapshot, qapp, tmp_path, monkeypatch):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"ANTERIOR")

    def fail(*args):
        raise OSError("Destino bloqueado")

    monkeypatch.setattr(business_report_service.os, "replace", fail)
    with pytest.raises(OSError):
        business_report_service.export_pdf(snapshot, path)
    assert path.read_bytes() == b"ANTERIOR"
    assert not list(tmp_path.glob(".zyra-pdf-*"))


def test_misma_persona_con_sesion_nueva_no_exporta_instantanea_anterior(snapshot, tmp_path):
    auth_service.logout()
    auth_service.login("ADMIN", "1234")
    with pytest.raises(auth_service.PermissionDenied):
        business_report_service.export_pdf(snapshot, tmp_path / "old.pdf")
    assert not (tmp_path / "old.pdf").exists()


@pytest.mark.parametrize("success", [True, False])
def test_respuesta_tardia_no_abre_dialogo_despues_de_salir(qapp, monkeypatch, success):
    from PySide6.QtWidgets import QWidget

    from zyra.ui import pdf_export

    parent = QWidget()
    controller = pdf_export.PdfExportController(parent)
    dialogs = []
    monkeypatch.setattr(pdf_export, "inform", lambda *args: dialogs.append(args))
    monkeypatch.setattr(pdf_export, "error", lambda *args: dialogs.append(args))
    controller.cancel()
    if success:
        controller._on_done("report.pdf")
    else:
        controller._on_failed("fallo")
    assert not dialogs
    assert controller._job is None
    parent.close()
