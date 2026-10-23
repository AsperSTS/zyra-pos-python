"""Alta rápida y cobro desde los controles reales del POS."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QWidget

from zyra.data.database import session_scope
from zyra.data.models import Loan, Sale, SaleItem
from zyra.services import cash_service, catalog_service
from zyra.ui.views import pos


@pytest.mark.parametrize("method", ["efectivo", "tarjeta", "transferencia", "fiado"])
def test_producto_comun_se_cobra_desde_el_pos(method, as_admin, qapp, monkeypatch):
    category_id = catalog_service.get_or_create_category("HOGAR")
    cash_service.open_session(100.0)
    notices = []
    monkeypatch.setattr(pos, "inform", lambda _parent, title, message: notices.append((title, message)))

    def create_product(dialog):
        dialog.inp_name.setText("COMAL DE BARRO")
        dialog.cmb_category.setCurrentIndex(1)
        dialog.inp_cost.setText("110")
        dialog.inp_price.setText("180")
        dialog.inp_quantity.setText("3")
        dialog.btn_save.click()
        return dialog.result()

    def pay(dialog):
        dialog._select_method(method)
        if method == "efectivo":
            dialog.inp_paid.setText("200")
        elif method == "fiado":
            dialog.inp_customer.setText("DOÑA MARY")
        assert dialog.btn_ok.isEnabled()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(pos.QuickProductDialog, "exec", create_product)
    monkeypatch.setattr(pos.PaymentDialog, "exec", pay)

    tab = pos.SaleTab(1)
    tab.show()
    qapp.processEvents()
    tab.btn_quick.click()

    assert len(tab.cart.lines) == 1
    assert tab.cart.total == 180.0
    product = catalog_service.get_product(tab.cart.lines[0].product_id)
    assert product.name == "COMAL DE BARRO"
    assert product.cost_price == 110.0
    assert product.stock == 3.0
    assert product.category_id == category_id

    tab.btn_pay.click()

    assert tab.cart.is_empty()
    expected_title = "Fiado registrado" if method == "fiado" else "Cobro exitoso"
    assert notices and notices[-1][0] == expected_title
    assert catalog_service.get_product(product.id).stock == 2.0
    with session_scope() as db:
        sale = db.query(Sale).one()
        item = db.query(SaleItem).one()
        assert sale.payment_method == method
        assert sale.total == 180.0
        assert item.unit_cost == 110.0
        assert item.quantity == 1.0
        assert (db.query(Loan).count() == 1) == (method == "fiado")
        if method == "fiado":
            assert sale.payment == 0.0
    assert cash_service.expected_now() == (280.0 if method == "efectivo" else 100.0)
    tab.close()


def test_producto_comun_con_media_unidad_conserva_su_existencia(as_admin, qapp, monkeypatch):
    def create_product(dialog):
        dialog.inp_name.setText("GRANEL DE PRUEBA")
        dialog.inp_cost.setText("20")
        dialog.inp_price.setText("30")
        dialog.inp_quantity.setText("0.5")
        dialog.btn_save.click()
        return dialog.result()

    monkeypatch.setattr(pos.QuickProductDialog, "exec", create_product)
    tab = pos.SaleTab(1)
    tab.show()
    qapp.processEvents()
    tab.btn_quick.click()

    assert len(tab.cart.lines) == 1
    assert catalog_service.get_product(tab.cart.lines[0].product_id).stock == 0.5
    assert tab.cart.lines[0].quantity == 0.5
    assert tab.cart.total == 15.0
    tab.close()


def test_producto_comun_exige_unidades_aunque_se_borre_el_valor_inicial(as_admin, qapp, monkeypatch):
    from zyra.ui.dialogs import quick_product

    warnings = []
    monkeypatch.setattr(quick_product, "warn", lambda _parent, title, _message: warnings.append(title))
    dialog = quick_product.QuickProductDialog()
    dialog.inp_name.setText("COMAL")
    dialog.inp_cost.setText("80")
    dialog.inp_price.setText("100")
    dialog.inp_quantity.clear()
    dialog.show()
    qapp.processEvents()

    dialog.btn_save.click()

    assert warnings == ["Falta la cantidad"]
    assert dialog.created is None
    assert catalog_service.list_products() == []
    dialog.close()


def test_abrir_caja_al_cobrar_no_pide_el_pago_otra_vez(catalog, qapp, monkeypatch):
    host = QWidget()
    calls = []
    notices = []

    class CashOpener:
        def open_register(self):
            cash_service.open_session(50.0)
            return True

    host.cash = CashOpener()
    tab = pos.SaleTab(1, host)
    tab._add(catalog.find_by_code("1001"))
    host.show()
    qapp.processEvents()

    def pay(dialog):
        calls.append(dialog.total)
        dialog.inp_paid.setText("50")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(pos.PaymentDialog, "exec", pay)
    monkeypatch.setattr(pos, "confirm", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(pos, "inform", lambda _parent, title, _message: notices.append(title))

    tab.btn_pay.click()

    assert calls == [20.0]
    assert notices == ["Cobro exitoso"]
    assert tab.cart.is_empty()
    with session_scope() as db:
        assert db.query(Sale).count() == 1
    host.close()


def test_cancelar_cobro_deja_carrito_y_stock_intactos(caja, qapp, monkeypatch):
    monkeypatch.setattr(pos.PaymentDialog, "exec", lambda _dialog: QDialog.DialogCode.Rejected)
    tab = pos.SaleTab(1)
    tab.show()
    qapp.processEvents()
    tab._add(caja.find_by_code("1001"))

    tab.btn_pay.click()

    assert tab.cart.total == 20.0
    assert caja.find_by_code("1001").stock == 10.0
    with session_scope() as db:
        assert db.query(Sale).count() == 0
    tab.close()


@pytest.mark.parametrize("key", [Qt.Key_Return, Qt.Key_F12])
def test_enter_y_f12_confirman_pago_valido(db, qapp, key):
    from zyra.ui.dialogs.payment import PaymentDialog

    dialog = PaymentDialog(20.0)
    dialog.show()
    qapp.processEvents()
    dialog.inp_paid.setText("50")

    QTest.keyClick(dialog.inp_paid, key)
    qapp.processEvents()

    assert dialog.result() == QDialog.DialogCode.Accepted


def test_pago_insuficiente_no_se_confirma_con_f12(db, qapp):
    from zyra.ui.dialogs.payment import PaymentDialog

    dialog = PaymentDialog(20.0)
    dialog.show()
    qapp.processEvents()
    dialog.inp_paid.setText("5")
    assert not dialog.btn_ok.isEnabled()

    QTest.keyClick(dialog.inp_paid, Qt.Key_F12)
    qapp.processEvents()

    assert dialog.result() != QDialog.DialogCode.Accepted
    dialog.close()


def test_cobrar_un_carrito_no_vacia_los_otros_tres(caja, qapp, monkeypatch):
    view = pos.POSView()
    view.show()
    qapp.processEvents()
    view.sale_tabs[0]._add(caja.find_by_code("1001"))
    view.sale_tabs[1]._add(caja.find_by_code("1002"))
    assert all(tab.cart.is_empty() for tab in view.sale_tabs[2:])

    def pay(dialog):
        dialog.inp_paid.setText("20")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(pos.PaymentDialog, "exec", pay)
    monkeypatch.setattr(pos, "inform", lambda *_args: None)
    view.sale_tabs[0].btn_pay.click()

    assert view.sale_tabs[0].cart.is_empty()
    assert view.sale_tabs[1].cart.total == 15.0
    assert caja.find_by_code("1002").stock == 2.0
    view.close()
