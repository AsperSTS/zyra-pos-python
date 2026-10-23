"""Sesiones completas: permisos, teclado y lector sin tocar la base real."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from test_ui_layout import _pump
from zyra.config.settings import get_settings
from zyra.data.models.cash import CASH_IN, CASH_OUT
from zyra.services import auth_service, catalog_service, setup_service
from zyra.ui.debug.overflow import find_overflow
from zyra.ui.main_window import MainWindow
from zyra.ui.views import pos


@pytest.fixture(scope="module", autouse=True)
def _style(qapp):
    from zyra.ui.stylesheet import build_stylesheet

    previous = qapp.styleSheet()
    qapp.setStyleSheet(build_stylesheet())
    yield
    qapp.setStyleSheet(previous)


@pytest.fixture()
def users(db):
    setup_service.create_owner(
        business_name="TIENDA DE PRUEBA", name="ROSA", email="rosa@ejemplo.com",
        password="tienda2026", pin="5829",
    )
    auth_service.create_user("LUIS", "7391")
    return {"owner": ("ROSA", "5829"), "cajero": ("LUIS", "7391")}


def _login(users, role, qapp):
    from zyra.ui.dialogs import LoginDialog

    auth_service.logout()
    dialog = LoginDialog()
    name, pin = users[role]
    dialog.cmb_user.setCurrentIndex(dialog.cmb_user.findData(name))
    dialog.show()
    dialog.activateWindow()
    qapp.processEvents()
    QTest.keyClicks(dialog.inp_pin, pin)
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.session is auth_service.current()
    assert dialog.session.role == role
    dialog.close()


def _window(qapp):
    settings = get_settings()
    settings.window_maximized = False
    settings.window_width, settings.window_height = 1280, 720
    window = MainWindow()
    window.showNormal()
    # El tamaño guardado no siempre se respeta al mostrar (la pantalla de pruebas
    # mide 800 px): se fija aquí para que la prueba mida 1280×720 de verdad.
    window.resize(1280, 720)
    window.activateWindow()
    _pump(qapp)
    return window


def test_codigo_tecleado_exactamente_gana_sobre_otro_con_el_mismo_prefijo(catalog, qapp):
    catalog.create_product({"barcode": "10019", "name": "AGUA", "sale_price": 10, "stock": 5})
    tab = pos.SaleTab(1)
    tab.show()
    tab.activateWindow()
    tab.txt_scan.setText("1001")
    QTest.qWait(220)
    QTest.keyClick(tab.txt_scan, Qt.Key_Return)
    assert [line.name for line in tab.cart.lines] == ["REFRESCO"]
    tab.close()


def test_lector_no_consulta_sugerencias_por_cada_caracter(catalog, qapp, monkeypatch):
    catalog.create_product({"barcode": "7501055300013", "name": "AGUA", "sale_price": 10, "stock": 5})
    searches = []
    original = catalog_service.search_products
    monkeypatch.setattr(catalog_service, "search_products", lambda text: searches.append(text) or original(text))
    tab = pos.SaleTab(1)
    tab.show()
    tab.activateWindow()
    tab.focus_input()
    qapp.processEvents()
    QTest.keyClicks(tab.txt_scan, "7501055300013", delay=1)
    QTest.keyClick(tab.txt_scan, Qt.Key_Return)
    QTest.qWait(220)
    assert [line.name for line in tab.cart.lines] == ["AGUA"]
    assert searches == []
    tab.close()


def test_cerrar_sesion_detiene_los_temporizadores(users, qapp):
    get_settings().session_timeout_minutes = 15
    _login(users, "owner", qapp)
    window = _window(qapp)
    window.navigate_to("Dashboard")
    assert window.dashboard._timer.isActive()
    assert window._idle_timer.isActive()
    window._logout()
    assert auth_service.current() is None
    assert not window.dashboard._timer.isActive()
    assert not window._checkpoint_timer.isActive()
    assert not window._idle_timer.isActive()


def test_sin_sesion_no_abre_alta_rapida(db, qapp, monkeypatch):
    notices = []
    opened = []
    monkeypatch.setattr(pos, "warn", lambda *_args: notices.append(True))
    monkeypatch.setattr(pos.QuickProductDialog, "exec", lambda _dialog: opened.append(True))
    tab = pos.SaleTab(1)
    tab._quick_create()
    assert notices and not opened
    tab.close()


@pytest.mark.parametrize("role", ["owner", "cajero"])
def test_navegacion_y_pantallas_vacias_respetan_el_rol(users, role, qapp, monkeypatch):
    from zyra.ui import main_window
    from zyra.ui.sidebar import NAV_ITEMS
    from zyra.ui.views.dashboard import PERIOD_TODAY

    _login(users, role, qapp)
    notices = []
    monkeypatch.setattr(main_window, "warn", lambda *_args: notices.append(True))
    window = _window(qapp)
    try:
        for index, item in enumerate(NAV_ITEMS):
            permitted = item.permission is None or auth_service.can(item.permission)
            assert window.sidebar.buttons[index].isVisible() == permitted
            previous = window.stack.currentIndex()
            QTest.keyClick(window, Qt.Key_1 + index, Qt.ControlModifier)
            for _ in range(4):
                qapp.processEvents()
            assert window.stack.currentIndex() == (index if permitted else previous)
            if permitted:
                view = window.views[index]
                tabs = getattr(view, "tabs", None)
                for page in range(tabs.count() if tabs is not None else 1):
                    if tabs is not None and not tabs.isTabVisible(page):
                        continue
                    if tabs is not None:
                        tabs.setCurrentIndex(page)
                    for _ in range(4):
                        qapp.processEvents()
                    assert not find_overflow(window), f"{role}: {item.label}: {find_overflow(window)}"
        assert len(notices) == (0 if role == "owner" else 4)
        window.navigate_to("Inventario")
        inventory = window.views[4]
        assert not inventory._rows
        assert inventory.btn_new.isVisible() == (role == "owner")
        assert inventory.btn_export.isVisible() == (role == "owner")
        assert inventory.btn_print.isVisible() == (role == "owner")
        window.navigate_to("Caja")
        assert window.cash.btn_open.isVisible()
        assert not window.cash.btn_close.isVisible()
        assert window.cash.tabs.isTabVisible(1) == (role == "owner")
        window.navigate_to("Créditos")
        assert window.views[5].btn_credit.isVisible() == (role == "owner")
        window.navigate_to("Dashboard")
        window.dashboard._on_period(PERIOD_TODAY)
        _pump(qapp)
        assert window.dashboard._data.tickets.value == 0
        if role == "cajero":
            assert window.dashboard._data.profit is None
        else:
            assert window.dashboard._data.profit.value == 0
    finally:
        window.close()


@pytest.mark.parametrize("role", ["owner", "cajero"])
def test_f1_a_f12_y_cobro_en_una_sesion_completa(users, role, qapp, monkeypatch):
    from zyra.services import cash_service

    catalog_service.create_product({"barcode": "1001", "name": "REFRESCO", "sale_price": 20, "stock": 5})
    _login(users, role, qapp)
    cash_service.open_session(100)
    notices, actions = [], []
    monkeypatch.setattr(pos, "warn", lambda *_args: notices.append(True))
    monkeypatch.setattr(pos, "inform", lambda *_args: None)
    window = _window(qapp)
    monkeypatch.setattr(window.cash, "register_movement", lambda kind: actions.append(kind))
    monkeypatch.setattr(window.cash, "close_register", lambda: actions.append("corte"))
    monkeypatch.setattr(window.pos, "_show_day_sales", lambda: actions.append("ventas"))

    def pay(dialog):
        dialog.inp_paid.setText("50")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(pos.PaymentDialog, "exec", pay)
    try:
        for key, expected in [(Qt.Key_F2, 5), (Qt.Key_F3, 4), (Qt.Key_F4, 4), (Qt.Key_F1, 0)]:
            QTest.keyClick(window, key)
            qapp.processEvents()
            assert window.stack.currentIndex() == expected
        QTest.keyClick(window, Qt.Key_F5)
        assert window.pos.tabs.currentIndex() == 1
        QTest.keyClick(window, Qt.Key_F6)
        assert window.pos.tabs.currentIndex() == 2
        tab = window.pos.sale_tabs[2]
        assert tab.txt_scan.hasFocus()
        QTest.keyClick(tab.txt_scan, Qt.Key_F10)
        assert tab.txt_scan.hasFocus()
        for key in (Qt.Key_F7, Qt.Key_F8, Qt.Key_F9, Qt.Key_F11):
            QTest.keyClick(tab.txt_scan, key)
        assert actions == ([CASH_IN, CASH_OUT, "ventas", "corte"] if role == "owner" else ["corte"])
        assert len(notices) == (0 if role == "owner" else 3)
        QTest.keyClicks(tab.txt_scan, "1001")
        QTest.keyClick(tab.txt_scan, Qt.Key_Return)
        assert tab.cart.total == 20
        QTest.keyClick(tab.txt_scan, Qt.Key_F12)
        assert tab.cart.is_empty()
        assert tab.txt_scan.hasFocus()
        assert cash_service.expected_now() == 120
    finally:
        window.close()


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_Enter])
def test_buscar_por_nombre_elegir_con_flechas_y_enter(catalog, key, qapp):
    catalog.create_product({"barcode": "1003", "name": "REFRESCO GRANDE", "sale_price": 30, "stock": 5})
    tab = pos.SaleTab(1)
    tab.show()
    tab.activateWindow()
    tab.txt_scan.setText("refresco")
    QTest.qWait(220)
    assert tab.txt_scan.text() == "REFRESCO"
    assert tab.tbl_suggestions.rowCount() == 2
    QTest.keyClick(tab.txt_scan, Qt.Key_Down)
    assert tab.tbl_suggestions.selected_row() == 1
    QTest.keyClick(tab.txt_scan, key)
    assert [line.name for line in tab.cart.lines] == ["REFRESCO GRANDE"]
    assert tab.txt_scan.hasFocus()
    tab.close()


def test_enter_no_agrega_la_sugerencia_de_una_busqueda_anterior(catalog, qapp):
    tab = pos.SaleTab(1)
    tab.show()
    tab.activateWindow()
    tab.txt_scan.setText("REF")
    QTest.qWait(220)
    tab.txt_scan.setText("GALLE")
    QTest.keyClick(tab.txt_scan, Qt.Key_Return)
    assert [line.name for line in tab.cart.lines] == ["GALLETAS"]
    tab.close()


def test_cobro_cancelado_y_dialogo_modal_conservan_ticket_y_foco(caja, qapp):
    window = _window(qapp)
    tab = window.pos.sale_tabs[0]
    tab._add(catalog_service.find_by_code("1001"))
    visited = []

    def cancel_payment():
        from PySide6.QtWidgets import QApplication

        dialog = QApplication.activeModalWidget()
        visited.append(dialog)
        QTest.keyClick(dialog, Qt.Key_F5)
        QTest.keyClick(dialog, Qt.Key_F6)
        dialog.reject()

    QTimer.singleShot(0, cancel_payment)
    tab.btn_pay.click()
    qapp.processEvents()
    assert visited
    assert window.pos.tabs.currentIndex() == 0
    assert tab.cart.total == 20
    # El backend offscreen no reactiva la ventana nativa al cerrar un modal.
    # El foco que recibirá cuando se active debe pertenecer al escáner.
    assert window.focusWidget() is tab.txt_scan
    window.close()


def test_atajos_del_pos_no_actuan_en_otras_pantallas(catalog, qapp, monkeypatch):
    window = _window(qapp)
    tab = window.pos.sale_tabs[0]
    tab._add(catalog_service.find_by_code("1001"))
    opened = []
    monkeypatch.setattr(pos.PaymentDialog, "exec", lambda _dialog: opened.append(True))
    window.navigate_to("Inventario")
    QTest.keyClick(window, Qt.Key_F12)
    QTest.keyClick(window, Qt.Key_F5)
    assert opened == []
    assert window.pos.tabs.currentIndex() == 0
    assert tab.cart.total == 20
    window.close()


@pytest.mark.parametrize("role", ["owner", "cajero"])
def test_ambos_roles_pueden_crear_producto_comun_con_ctrl_p(users, role, qapp, monkeypatch):
    category = catalog_service.get_or_create_category("HOGAR")
    _login(users, role, qapp)
    window = _window(qapp)

    def create(dialog):
        dialog.inp_name.setText("comal de barro")
        dialog.cmb_category.setCurrentIndex(1)
        dialog.inp_cost.setText("80")
        dialog.inp_price.setText("120")
        dialog.inp_quantity.setText("2")
        dialog.btn_save.click()
        return dialog.result()

    monkeypatch.setattr(pos.QuickProductDialog, "exec", create)
    tab = window.pos.sale_tabs[0]
    QTest.keyClick(tab.txt_scan, Qt.Key_P, Qt.ControlModifier)
    assert tab.cart.total == 120
    product = catalog_service.get_product(tab.cart.lines[0].product_id)
    assert product.name == "COMAL DE BARRO"
    assert product.category_id == category
    assert product.stock == 2
    assert tab.txt_scan.hasFocus()
    window.navigate_to("Inventario")
    from zyra.ui.views.inventory import COL_ACTIONS
    from zyra.ui.widgets import DRAW_ROLE

    # Las acciones se pintan (no son botones): están en los datos de la celda y solo el dueño tiene las de edición.
    acciones = window.views[4].table.table.item(0, COL_ACTIONS).data(DRAW_ROLE)
    assert {a.key for a in acciones} >= {"editar", "quitar"} if role == "owner" else not any(a.key == "editar" for a in acciones)
    window.close()


def test_cantidades_y_cuatro_tickets_se_operan_con_teclado(catalog, qapp, monkeypatch):
    window = _window(qapp)
    tab = window.pos.sale_tabs[0]
    product = catalog_service.find_by_code("1001")
    tab._add(product)
    QTest.keyClick(tab.txt_scan, Qt.Key_Plus)
    assert tab.cart.lines[0].quantity == 2
    QTest.keyClick(tab.txt_scan, Qt.Key_Minus)
    assert tab.cart.lines[0].quantity == 1
    monkeypatch.setattr(pos.QInputDialog, "getDouble", lambda *_args: (3, True))
    QTest.keyClick(tab.txt_scan, Qt.Key_Insert)
    assert tab.cart.lines[0].quantity == 3
    tab.txt_scan.setText("XYZ")
    QTest.keyClick(tab.txt_scan, Qt.Key_Minus)
    assert tab.cart.lines[0].quantity == 3
    QTest.keyClick(tab.txt_scan, Qt.Key_Escape)
    assert tab.txt_scan.text() == ""
    assert not tab._suggestions_box.isVisible()
    QTest.keyClick(tab.txt_scan, Qt.Key_Delete)
    assert tab.cart.is_empty()
    for index in range(4):
        QTest.keyClick(window, Qt.Key_1 + index, Qt.AltModifier)
        assert window.pos.tabs.currentIndex() == index
        window.pos.sale_tabs[index]._add(product)
    warnings = []
    monkeypatch.setattr(pos, "warn", lambda *_args: warnings.append(True))
    QTest.keyClick(window, Qt.Key_F6)
    assert warnings == [True]
    assert window.pos.tabs.currentIndex() == 3
    QTest.keyClick(window, Qt.Key_F5)
    assert window.pos.tabs.currentIndex() == 0
    assert all(ticket.cart.total == 20 for ticket in window.pos.sale_tabs)
    window.close()


@pytest.mark.parametrize("confirm_logout", [False, True])
def test_cerrar_sesion_con_ticket_pendiente_pide_confirmacion(catalog, qapp, monkeypatch, confirm_logout):
    from zyra.ui import main_window

    window = _window(qapp)
    window.pos.sale_tabs[0]._add(catalog_service.find_by_code("1001"))
    notices = []
    monkeypatch.setattr(main_window, "confirm", lambda *_args, **_kwargs: notices.append(True) or confirm_logout)
    window._logout()
    assert notices == [True]
    assert (auth_service.current() is None) == confirm_logout
    assert window.isVisible() != confirm_logout
    if not confirm_logout:
        assert window.pos.sale_tabs[0].cart.total == 20
        window.close()


def test_codigo_desconocido_cancelado_no_agrega_y_limpia_el_buscador(catalog, qapp, monkeypatch):
    asked = []
    monkeypatch.setattr(pos, "confirm", lambda *_args: asked.append(True) or False)
    tab = pos.SaleTab(1)
    tab.show()
    tab.activateWindow()
    tab.focus_input()
    qapp.processEvents()
    QTest.keyClicks(tab.txt_scan, "7501234599990", delay=1)
    QTest.keyClick(tab.txt_scan, Qt.Key_Return)
    assert asked == [True]
    assert tab.cart.is_empty()
    assert not tab.txt_scan.text()
    assert tab.txt_scan.hasFocus()
    tab.close()


def test_ventana_cerrada_destruye_sus_widgets(users, qapp):
    from PySide6.QtCore import QCoreApplication, QEvent

    _login(users, "owner", qapp)
    window = _window(qapp)
    destroyed = []
    window.destroyed.connect(lambda: destroyed.append(True))
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert destroyed == [True]


def test_busqueda_pendiente_se_recupera_al_volver_al_pos(catalog, qapp):
    window = _window(qapp)
    tab = window.pos.sale_tabs[0]
    tab.txt_scan.setText("REF")
    window.navigate_to("Inventario")
    assert not tab._search_timer.isActive()
    window.navigate_to("Punto de Venta")
    QTest.qWait(220)
    assert [product.name for product in tab._suggestions] == ["REFRESCO"]
    assert tab._suggestions_box.isVisible()
    window.close()
