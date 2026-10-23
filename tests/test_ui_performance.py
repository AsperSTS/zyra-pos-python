"""Rendimiento de la interfaz: lo que hace sentir lenta a la caja y se puede vigilar sin depender de la velocidad de la máquina.

Contexto: Inventario tardaba ~1 s en una Mac M1 con la ventana congelada, porque creaba ~3,000 widgets (una insignia y cuatro
botones por producto) cada vez que se entraba, aunque nada hubiera cambiado. Se arregló pintando esas celdas y recordando lo
dibujado mientras los datos no cambien. Estas pruebas vigilan la ESTRUCTURA (que no se vuelvan a crear widgets por fila, que no
se recalcule de más) y ponen topes de tiempo muy holgados para atrapar un retroceso grande, no una variación de la máquina.
`docs/benchmark_ui.py` mide los tiempos reales (tiempo, CPU y RAM por pantalla).
"""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from zyra.data import revision
from zyra.data.database import session_scope
from zyra.data.models import Category, Product
from zyra.services import catalog_service
from zyra.ui.views.inventory import COL_ACTIONS, COL_STOCK, InventoryView
from zyra.ui.widgets import DRAW_ROLE, IconButton


@pytest.fixture()
def catalogo_grande(as_admin):
    """600 productos, como el catálogo de una tienda mixta."""
    with session_scope(write=True) as db:
        categoria = Category(name="VARIOS")
        db.add(categoria)
        db.flush()
        db.add_all([
            Product(barcode=f"7500{n:06d}", name=f"PRODUCTO {n:04d}", search_name=f"PRODUCTO {n:04d}", sale_price=20.0 + n % 50,
                    cost_price=10.0 + n % 20, stock=float(n % 12), stock_min=3.0, category_id=categoria.id, unit="PIEZA")
            for n in range(600)
        ])
    return 600


def test_inventario_no_crea_widgets_por_fila(catalogo_grande, qapp):
    vista = InventoryView()
    vista.refresh()
    tabla = vista.table.table
    assert tabla.rowCount() == catalogo_grande
    assert tabla.findChildren(IconButton) == []  # las acciones se pintan
    assert all(tabla.cellWidget(row, column) is None for row in (0, 300, 599) for column in range(tabla.columnCount()))
    assert tabla.item(0, COL_STOCK).data(DRAW_ROLE)[1] in {"danger", "warning", "neutral"}
    assert tabla.item(0, COL_ACTIONS).data(DRAW_ROLE)
    vista.close()


def test_recalcular_600_productos_tiene_un_tope_holgado(catalogo_grande, qapp):
    vista = InventoryView()
    vista.refresh()  # la primera vez crea cosas de Qt que no son del cálculo
    tiempos = []
    for _ in range(3):
        inicio = time.perf_counter()
        vista.refresh()
        qapp.processEvents()
        tiempos.append(time.perf_counter() - inicio)
    assert sorted(tiempos)[1] < 1.5, f"{sorted(tiempos)[1]:.2f} s: Inventario volvió a ser lento (en una M1 son ~0.1 s)"
    vista.close()


def test_entrar_de_nuevo_sin_cambios_no_recalcula(catalogo_grande, qapp, monkeypatch):
    vista = InventoryView()
    llamadas = []
    original = vista.refresh
    monkeypatch.setattr(vista, "refresh", lambda: (llamadas.append(1), original())[1])
    vista.on_enter()
    assert len(llamadas) == 1
    for _ in range(5):
        vista.on_enter()
    assert len(llamadas) == 1  # nada cambió: no se volvió a consultar ni a armar
    vista.close()


def test_si_cambia_algo_se_recalcula(catalogo_grande, qapp, monkeypatch):
    vista = InventoryView()
    llamadas = []
    original = vista.refresh
    monkeypatch.setattr(vista, "refresh", lambda: (llamadas.append(1), original())[1])
    vista.on_enter()
    catalog_service.create_product({"barcode": "999111", "name": "NUEVO", "sale_price": 10.0, "cost_price": 5.0, "stock": 1.0, "stock_min": 0.0})
    vista.on_enter()
    assert len(llamadas) == 2
    assert any(p.name == "NUEVO" for p in vista._all)
    vista.close()


def test_invalidar_obliga_a_recalcular(catalogo_grande, qapp, monkeypatch):
    vista = InventoryView()
    llamadas = []
    original = vista.refresh
    monkeypatch.setattr(vista, "refresh", lambda: (llamadas.append(1), original())[1])
    vista.on_enter()
    vista.on_enter()
    vista.invalidate()
    vista.on_enter()
    assert len(llamadas) == 2
    vista.close()


def test_el_cambio_de_dia_tambien_recalcula(catalogo_grande, qapp, monkeypatch):
    import datetime as dt

    from zyra.ui.views import base

    vista = InventoryView()
    llamadas = []
    original = vista.refresh
    monkeypatch.setattr(vista, "refresh", lambda: (llamadas.append(1), original())[1])
    vista.on_enter()
    vista.on_enter()
    assert len(llamadas) == 1
    monkeypatch.setattr(base, "_today", lambda: dt.date.today() + dt.timedelta(days=1))
    vista.on_enter()
    assert len(llamadas) == 2  # el crédito vencido de ayer no es el de hoy
    vista.close()


def test_una_pantalla_que_depende_de_la_hora_no_se_guarda(qapp):
    from zyra.ui.views import DashboardView, POSView

    assert DashboardView.cache_by_revision is False and POSView.cache_by_revision is False


# ── el contador de cambios ───────────────────────────────────────────────────────────────────


def test_escribir_sube_el_contador_y_leer_no(as_admin):
    antes = revision.current()
    with session_scope() as db:
        db.query(Product).count()
    assert revision.current() == antes
    catalog_service.create_product({"barcode": "1", "name": "A", "sale_price": 5.0, "cost_price": 2.0, "stock": 1.0, "stock_min": 0.0})
    assert revision.current() > antes


def test_cambiar_de_base_sube_el_contador(db):
    from zyra.data.database import reset_db

    antes = revision.current()
    reset_db(str(db.engine.url))
    assert revision.current() > antes


def test_una_actualizacion_masiva_tambien_cuenta(as_admin):
    catalog_service.create_product({"barcode": "1", "name": "A", "sale_price": 5.0, "cost_price": 2.0, "stock": 1.0, "stock_min": 0.0})
    antes = revision.current()
    with session_scope(write=True) as db:
        db.query(Product).update({Product.stock_min: 2.0})
    assert revision.current() > antes


# ── la ventana ───────────────────────────────────────────────────────────────────────────────


def test_un_rol_sin_permiso_no_puede_abrir_la_pantalla_prohibida(as_admin, qapp, monkeypatch):
    """El cajero no abre Reportes: pedirla muestra el aviso y se queda donde estaba."""
    from zyra.data.models.users import ROLE_CASHIER
    from zyra.services import auth_service
    from zyra.ui import main_window
    from zyra.ui.main_window import PAGE_REPORTS, MainWindow

    auth_service.create_user("JUANA", "5678", ROLE_CASHIER)
    auth_service.logout()
    auth_service.login("JUANA", "5678")
    avisos = []
    monkeypatch.setattr(main_window, "warn", lambda *args: avisos.append(args))
    ventana = MainWindow()
    try:
        ventana.navigate(PAGE_REPORTS)
        assert avisos and ventana.stack.currentIndex() != PAGE_REPORTS
    finally:
        ventana.close()


_SCRIPT_MEMORIA = r"""
import gc, os, subprocess, sys, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["ZYRA_DATA_DIR"] = tempfile.mkdtemp()
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
app = QApplication([])
from zyra.data.database import get_db, session_scope
get_db()
from zyra.data.models import Category, Product, User
from zyra.data.models.users import ROLE_OWNER
from zyra.services import auth_service
with session_scope(write=True) as db:
    owner = User(name="BANCO", role=ROLE_OWNER); owner.set_pin("4321"); db.add(owner)
    cat = Category(name="VARIOS"); db.add(cat); db.flush()
    db.add_all([Product(barcode=f"7500{n:06d}", name=f"PRODUCTO {n:04d}", search_name=f"PRODUCTO {n:04d}", sale_price=20.0 + n % 50,
                        cost_price=10.0, stock=float(n % 12), stock_min=3.0, category_id=cat.id, unit="PIEZA") for n in range(600)])
auth_service.login("BANCO", "4321")
from zyra.ui.main_window import MainWindow
window = MainWindow(); window.show()
for _i in range(9):
    window.views[_i]
def rss():
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True).stdout.strip()) / 1024
def vuelta():
    for index in range(9):
        window.navigate(index)
        window.views[index].refresh()  # fuerza el recálculo: lo peor que puede pasar
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # `deleteLater` solo corre aquí, no en processEvents
        gc.collect()
for _ in range(5):
    vuelta()  # calentamiento: cachés de Qt, de matplotlib y del asignador
base = rss()
for _ in range(30):
    vuelta()
print("CRECIMIENTO_MB", round(rss() - base, 1))
"""


@pytest.mark.skipif(sys.platform == "win32", reason="mide la memoria con `ps`")
def test_recorrer_las_pantallas_muchas_veces_no_hace_crecer_la_memoria():
    """Un widget por fila que no se libera se nota aquí. Se mide en un proceso aparte y limpio: dentro de la suite completa el
    asignador ya arrastra la memoria de cientos de pruebas y el número no significa nada."""
    import os
    from pathlib import Path

    src = str(Path(__file__).resolve().parent.parent / "src")
    entorno = dict(os.environ, PYTHONPATH=src, QT_QPA_PLATFORM="offscreen")
    resultado = subprocess.run([sys.executable, "-c", _SCRIPT_MEMORIA], capture_output=True, text=True, timeout=300, env=entorno)
    assert resultado.returncode == 0, resultado.stderr[-1500:]
    crecimiento = float(next(l for l in resultado.stdout.splitlines() if l.startswith("CRECIMIENTO_MB")).split()[1])
    assert crecimiento < 60, f"la memoria creció {crecimiento:.0f} MB tras 30 vueltas: ¿hay widgets que no se liberan?"


def test_armar_la_ventana_no_abre_ventanas_sueltas(as_admin, qapp):
    """Mostrar (`setVisible(True)`) un botón que aún no tiene padre lo abre como una ventana suelta: parpadea en pantalla y
    le quita el foco a la caja. Pasaba con los botones PDF y Temporadas del tablero."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    from zyra.ui.main_window import MainWindow

    sueltas = []

    class Vigilante(QObject):
        def eventFilter(self, objeto, evento):  # noqa: N802
            if evento.type() == QEvent.Show and isinstance(objeto, QWidget) and objeto.isWindow():
                sueltas.append(type(objeto).__name__)
            return False

    vigilante = Vigilante()
    qapp.installEventFilter(vigilante)
    ventana = MainWindow()
    try:
        qapp.processEvents()
        ventana.showNormal()
        ventana.activateWindow()
        qapp.processEvents()
        assert [nombre for nombre in sueltas if nombre != "MainWindow"] == []  # solo la ventana principal se muestra
        assert qapp.activeWindow() is ventana
    finally:
        qapp.removeEventFilter(vigilante)
        ventana.close()
