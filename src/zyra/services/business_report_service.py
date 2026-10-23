"""Instantánea autorizada para PDF: sólo agregados y datos de productos."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import and_, func, or_

from zyra.config.paths import demo_mode
from zyra.config.settings import get_settings
from zyra.core.formatting import fmt_money
from zyra.core.periods import PeriodWindow, local_now
from zyra.core.serialization import Serializable
from zyra.data.models import Loan, Product
from zyra.services import audit_service, auth_service, reports_service
from zyra.services.dashboard_service import CategoryShare, category_shares
from zyra.services.financial_summary import read_scope
from zyra.services.reports_service import SalesReport


@dataclass(frozen=True)
class ReportNotice(Serializable):
    level: str
    title: str
    detail: str


@dataclass(frozen=True)
class BusinessReport(Serializable):
    business_name: str
    demo: bool
    captured_at: dt.datetime
    report: SalesReport
    categories: list[CategoryShare]
    notices: list[ReportNotice]
    owner_id: int
    session_started: dt.datetime


def require_export(owner_id: int | None = None, session_started: dt.datetime | None = None):
    session = auth_service.require("ver_reportes")
    if auth_service.is_expired() or (owner_id is not None and (
        session.user_id != owner_id or session.started_at != session_started
    )):
        raise auth_service.PermissionDenied("La sesión cambió o venció durante la exportación.")
    return session


def capture(window: PeriodWindow, *, group: str | None = None,
            expected_session: auth_service.Session | None = None) -> BusinessReport:
    session = require_export(
        expected_session.user_id if expected_session else None,
        expected_session.started_at if expected_session else None,
    )
    captured_at = dt.datetime.now()
    if (not isinstance(window, PeriodWindow) or
            local_now(window.start) > local_now(window.end) or
            window.end > captured_at or (window.end - window.start).days > 366):
        raise ValueError("Elija un período válido de hasta un año, sin fechas futuras.")
    for value in (window.previous_start, window.previous_end):
        local_now(value)
    if window.previous_start > window.previous_end or group is not None and group not in reports_service.GROUP_LABELS:
        raise ValueError("Elija un período y una agrupación válidos.")
    with read_scope() as db:
        report = reports_service.build(window.start.date(), window.end.date(), group,
                                       db=db, _window=window)
        categories = category_shares(db, window.start, window.end)
        notices = []
        active = db.query(Product).filter(Product.active.is_(True))
        empty = active.filter(Product.stock <= 0).count()
        low = active.filter(Product.stock > 0, Product.stock <= Product.stock_min).count()
        if empty:
            notices.append(ReportNotice("Urgente", f"{empty} {'producto agotado' if empty == 1 else 'productos agotados'}", "Revise existencias y compras antes de vender."))
        if low:
            notices.append(ReportNotice("Revisar", f"{low} {'producto' if low == 1 else 'productos'} con stock bajo", "Prepara el resurtido del inventario."))
        count, balance = (db.query(func.count(Loan.id), func.sum(Loan.amount - Loan.amount_paid))
                          .filter(Loan.is_paid.is_(False), Loan.amount > Loan.amount_paid,
                                  or_(Loan.next_due_date < captured_at,
                                      and_(Loan.next_due_date.is_(None), Loan.date_issued < captured_at - dt.timedelta(days=30))))
                          .one())
        if count:
            notices.append(ReportNotice("Urgente", f"{count} {'crédito atrasado' if count == 1 else 'créditos atrasados'}",
                                        f"Saldo pendiente actual: {fmt_money(float(balance or 0))}. Consulta Créditos para el seguimiento."))
        if report.net < 0:
            notices.append(ReportNotice("Revisar", "Resultado estimado negativo",
                                        "La utilidad neta de devoluciones no cubre los gastos registrados del período."))
        notices.sort(key=lambda notice: {"Urgente": 0, "Revisar": 1}.get(notice.level, 2))
    require_export(session.user_id, session.started_at)
    return BusinessReport(get_settings().business_name, bool(demo_mode()), captured_at,
                          report, categories, notices, session.user_id, session.started_at)


class ExportCancelled(RuntimeError):
    """Cancelación solicitada; el destino anterior se conserva."""


def export_pdf(snapshot: BusinessReport, destination: str | Path, *,
               cancelled: Callable[[], bool] = lambda: False,
               progress: Callable[[int, str], None] = lambda *_args: None) -> Path:
    """Renderizar en privado; publicar sólo tras verificar permiso y cancelación."""
    require_export(snapshot.owner_id, snapshot.session_started)
    destination = Path(destination)
    if destination.suffix.lower() != ".pdf" or not destination.parent.is_dir():
        raise ValueError("Elija un archivo PDF en una carpeta existente.")
    temporary = None
    outcome = "fallo"

    def checkpoint() -> None:
        if cancelled():
            raise ExportCancelled("Exportación cancelada.")

    try:
        checkpoint()
        descriptor, name = tempfile.mkstemp(prefix=".zyra-pdf-", suffix=".tmp", dir=destination.parent)
        os.close(descriptor)
        temporary = Path(name)
        progress(35, "Dibujando páginas")
        from zyra.ui.report_pdf import render_pdf

        render_pdf(snapshot, temporary, checkpoint)
        checkpoint()
        with temporary.open("rb") as stream:
            if stream.read(5) != b"%PDF-":
                raise ValueError("No se pudo generar un PDF válido.")
            stream.seek(max(0, temporary.stat().st_size - 128))
            if b"%%EOF" not in stream.read():
                raise ValueError("El PDF quedó incompleto.")
            os.fsync(stream.fileno())
        progress(95, "Publicando archivo")
        require_export(snapshot.owner_id, snapshot.session_started)
        checkpoint()
        os.replace(temporary, destination)
        temporary = None
        outcome = "completado"
        # Tras publicar, ninguna devolución de progreso puede convertir éxito en fallo.
        return destination
    except ExportCancelled:
        outcome = "cancelado"
        raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        audit_service.record("reporte.pdf.exportar", target_type="reporte",
                             user_id=snapshot.owner_id, user_name=f"Usuario #{snapshot.owner_id}",
                             detail=f"{outcome}; {snapshot.report.window.start:%Y-%m-%d} a {snapshot.report.window.end:%Y-%m-%d}; DEMO={snapshot.demo}")
