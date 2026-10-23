"""Autoprueba: `Zyra.exe --autoprueba`.

Recorre lo que de verdad se rompe al empaquetar o al cambiar de computadora: que la base se cree, que se pueda vender,
descontar, devolver y cancelar, que los reportes, el respaldo y la importación funcionen, que las ventanas se construyan y
que los íconos, las gráficas y el PDF salgan. Todo en una carpeta de datos TEMPORAL: jamás toca los datos del negocio.

Pensada para el binario compilado (donde faltan módulos o archivos que en desarrollo sí están) y para la primera sesión por
AnyDesk en la PC de la tienda. Imprime el resultado y también lo guarda en un archivo (el .exe de Windows no tiene consola).
Código de salida 0 si todo salió bien, 1 si algo falló.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path


def _say(text: str) -> None:
    """Imprime sin que la consola mande: el .exe de Windows no tiene `stdout` y una consola ASCII no sabe de acentos."""
    stream = sys.stdout
    if stream is None:
        return
    try:
        print(text, file=stream)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        print(text.encode(encoding, errors="replace").decode(encoding), file=stream)
    except (OSError, ValueError):
        pass  # consola cerrada: el reporte igual queda en el archivo


class _Report:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.failures = 0
        self.total = 0

    def run(self, name: str, step) -> None:
        self.total += 1
        started = time.perf_counter()
        try:
            detail = step()
            self.lines.append(f"[OK    ] {name} ({(time.perf_counter() - started) * 1000:.0f} ms)" + (f" — {detail}" if detail else ""))
        except Exception as exc:  # una falla se anota y la prueba sigue: se quiere ver TODO lo que no funciona
            self.failures += 1
            first = "".join(traceback.format_exception_only(type(exc), exc)).strip()
            self.lines.append(f"[FALLA ] {name}: {first}")
            self.lines.append("         " + traceback.format_exc().strip().splitlines()[-3].strip())

    def text(self, header: list[str]) -> str:
        verdict = "AUTOPRUEBA OK" if not self.failures else f"AUTOPRUEBA CON {self.failures} FALLA(S)"
        return "\n".join([*header, "", *self.lines, "", f"{verdict}: {self.total - self.failures} de {self.total} pasos."])


def run(output: str | None = None, notify: bool = False) -> int:
    from zyra import APP_NAME, APP_VERSION
    from zyra.config.paths import ENV_DATA_DIR, is_frozen

    workspace = Path(tempfile.mkdtemp(prefix="zyra-autoprueba-"))
    os.environ[ENV_DATA_DIR] = str(workspace)
    os.environ.pop("ZYRA_DATABASE_URL", None)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # sin ventanas: corre igual por AnyDesk o en un servidor

    report = _Report()
    header = [f"{APP_NAME} {APP_VERSION} — autoprueba", f"Python {sys.version.split()[0]} · {'compilado' if is_frozen() else 'desarrollo'} · {sys.platform}",
              f"Datos temporales: {workspace}"]
    state: dict = {}

    # Qt necesita su aplicación ANTES de cualquier fuente o ventana (el PDF y las gráficas también las usan).
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)

    def database():
        from zyra.config.settings import reload_settings
        from zyra.data.database import get_db, reset_db
        from zyra.data.money_migration import schema_version

        reload_settings()
        manager = reset_db(f"sqlite:///{workspace / 'zyra.db'}")
        healthy, detail = get_db().integrity_check()
        assert healthy, detail
        assert schema_version(manager.engine) == 2, "la base nueva debe nacer en el esquema v2 (dinero en centavos)"
        state["manager"] = manager
        return "esquema v2, integridad ok"

    def owner():
        from zyra.data.models import User
        from zyra.data.models.users import ROLE_OWNER
        from zyra.data.database import session_scope
        from zyra.services import auth_service

        with session_scope(write=True) as db:
            dueno = User(name="DUENA", role=ROLE_OWNER)
            dueno.set_pin("5829")
            db.add(dueno)
        auth_service.logout()
        assert auth_service.login("DUENA", "5829").name == "DUENA"

    def catalog():
        from zyra.services import catalog_service

        catalog_service.create_product({"barcode": "1001", "name": "REFRESCO", "sale_price": 20.0, "cost_price": 12.35, "stock": 10.0, "stock_min": 3.0})
        catalog_service.create_product({"barcode": "1002", "name": "GALLETAS", "sale_price": 15.0, "cost_price": 9.0, "stock": 2.0, "stock_min": 1.0})
        found = catalog_service.find_for_sale("1001")
        assert (found.sale_price, found.cost_price) == (20.0, 12.35)

    def selling():
        from zyra.core.discounts import AMOUNT, Discount
        from zyra.services import cash_service, catalog_service, returns_service, sales_service

        cash_service.open_session(100.0)
        cart = sales_service.Cart()
        cart.add(catalog_service.find_for_sale("1001"), 3.0)  # 60.00
        cart.add(catalog_service.find_for_sale("1002"), 1.0)  # 15.00
        cart.set_line_discount(0, Discount(AMOUNT, 0.2))  # 59.80 + 15.00
        sale = sales_service.checkout(cart, "efectivo", 100.0)
        assert (sale.total, sale.change) == (74.8, 25.2), (sale.total, sale.change)
        line = returns_service.sale_for_return(sale.sale_id).lines[0]
        refund = returns_service.register_refund(sale.sale_id, {line.sale_item_id: 1})
        assert refund.total == 19.93, refund.total  # 59.80 / 3 = 19.9333…, lo pagado y no el precio de lista
        second = sales_service.Cart()
        second.add(catalog_service.find_for_sale("1002"), 1.0)
        cancelled = sales_service.checkout(second, "efectivo", 15.0)
        sales_service.cancel_sale(cancelled.sale_id, "autoprueba")
        state["sale_id"] = sale.sale_id
        from zyra.ui.dialogs import RefundDialog

        dialog = RefundDialog(sale.sale_id)  # la ventana de devolución con la venta que acabamos de hacer
        dialog.grab()
        dialog.close()
        return "venta con descuento, devolución y cancelación"

    def credit():
        from zyra.services import loans_service

        loan = loans_service.create_loan("DOÑA MARY", 0.30)
        loans_service.register_payment(loan, 0.10)
        row = loans_service.register_payment(loan, 0.20)
        assert row.is_paid and row.pending == 0.0, "0.30 abonado en 0.10 y 0.20 debe saldar exacto"

    def reports():
        import datetime as dt

        from zyra.core.periods import window_for
        from zyra.services import dashboard_service, seasons_service
        from zyra.services.dashboard_service import PERIOD_TODAY

        data = dashboard_service.load(PERIOD_TODAY)
        assert data.revenue.value > 0
        seasons_service.profile(dt.datetime.now())
        state["window"] = window_for(PERIOD_TODAY)

    def pdf():
        from zyra.services import business_report_service

        snapshot = business_report_service.capture(state["window"])
        target = workspace / "reporte.pdf"
        business_report_service.export_pdf(snapshot, target)
        assert target.read_bytes()[:5] == b"%PDF-" and target.stat().st_size > 1000
        return f"{target.stat().st_size // 1024} KB"

    def backup():
        from zyra.services import backup_service

        path = backup_service.create_backup(destination=workspace / "prueba.zyrabak")
        ok, detail = backup_service.verify(path)
        assert ok, detail
        backup_service.restore_backup(path)
        from zyra.services import catalog_service

        assert catalog_service.find_for_sale("1001") is not None, "tras restaurar debe seguir el catálogo"

    def importing():
        import sqlite3

        from sqlalchemy import create_engine

        from zyra.data.migrations import sync_schema
        from zyra.migration.eleventa.direct import Report, _Run
        from zyra.services import auth_service, import_service

        source = workspace / "importada.sqlite"
        sync_schema(create_engine(f"sqlite:///{source}"), backup=False)
        con = sqlite3.connect(source)
        run = _Run(con, Report("PDVDATA.FDB", "0" * 64, 1, "11.2"))
        run.insert("products", {"barcode": "9001", "name": "PRODUCTO IMPORTADO", "search_name": "PRODUCTO IMPORTADO", "sale_price": 1000})
        run.insert("migration_runs", {"started_at": "2025-01-01 00:00:00", "source_name": "x", "source_sha256": "0" * 64,
                                      "source_size": 1, "ods": "11.2", "status": "ok"})
        con.commit()
        con.close()
        import_service.adopt(source)
        auth_service.logout()
        assert auth_service.login("DUENA", "5829").name == "DUENA", "los usuarios deben sobrevivir a 'usar esta base'"
        return "importación de prueba adoptada; el dueño conserva su PIN"

    def ui():
        from zyra.ui.dialogs import (
            DiscountDialog,
            ImportEleventaDialog,
            QuickProductDialog,
            SeasonsDialog,
        )
        from zyra.ui.icons import icon
        from zyra.ui.views.dashboard import DashboardView
        from zyra.ui.views.pos import POSView
        from zyra.ui.views.settings import SettingsView

        for name in ("cobrar", "agregar", "reportes", "descuento", "importar"):
            assert not icon(name).isNull(), f"el ícono «{name}» no cargó (¿faltan las fuentes de qtawesome?)"
        widgets = [DiscountDialog("Descuento", 100.0), QuickProductDialog(), SeasonsDialog(), ImportEleventaDialog(),
                   DashboardView(), POSView(), SettingsView()]
        for widget in widgets:
            widget.grab()  # fuerza el dibujo
            widget.close()
        app.processEvents()
        return f"{len(widgets)} ventanas"

    def charts():
        from zyra.ui.widgets.charts import MplCanvas

        canvas = MplCanvas(4, 2)
        canvas.figure.subplots().plot([1, 2, 3], [3, 1, 2])
        canvas.draw()  # matplotlib dibuja con sus fuentes empaquetadas
        assert canvas.grab().width() > 0

    for name, step in (
        ("Crear la base (esquema v2)", database), ("Crear al dueño y entrar", owner), ("Catálogo", catalog),
        ("Vender, descontar, devolver y cancelar", selling), ("Fiado exacto en centavos", credit),
        ("Tablero y temporadas", reports), ("Reporte en PDF", pdf), ("Respaldo y restauración", backup),
        ("Importar y usar la base (con usuarios)", importing), ("Ventanas e íconos", ui), ("Gráficas", charts),
    ):
        report.run(name, step)

    text = report.text(header)
    destination = Path(output) if output else Path(tempfile.gettempdir()) / "zyra-autoprueba.txt"
    try:  # primero el archivo: es lo que se lee cuando no hay consola
        destination.write_text(text + "\n", encoding="utf-8")
        saved = f"Reporte guardado en: {destination}"
    except OSError as exc:
        saved = f"No se pudo guardar el reporte en {destination}: {exc}"
    _say(text)
    _say("\n" + saved)
    if notify:  # el .exe de Windows no tiene consola: el resultado se muestra en una ventana
        from PySide6.QtWidgets import QMessageBox

        box = QMessageBox.Information if report.failures == 0 else QMessageBox.Warning
        verdict = text.splitlines()[-1]
        QMessageBox(box, "Autoprueba de Zyra", f"{verdict}\n\nReporte guardado en:\n{destination}").exec()
    manager = state.get("manager")
    if manager is not None:
        try:
            from zyra.data.database import get_db

            get_db().dispose()
        except Exception:
            pass
    return 0 if report.failures == 0 else 1
