"""Paso 3.6: el corte de caja es opcional y se puede cerrar sin contar.

Lo que protegen:
* Por defecto se puede vender sin abrir caja (la tienda no hace corte).
* Cerrar sin conteo congela lo esperado, NO inventa un conteo ni un faltante, y queda registrado como tal.
* Quien sí cuenta sigue viendo sus diferencias, y los "sin conteo" no ensucian la lista de cortes que no cuadraron.
"""

from __future__ import annotations

import pytest

from zyra.config.settings import Settings, get_settings
from zyra.data.database import session_scope
from zyra.data.models.cash import STATUS_CLOSED, CashSession
from zyra.services import audit_service, cash_service, catalog_service, sales_service
from zyra.services.cash_service import CashError


def _vender(codigo="1001", cantidad=2.0):
    cart = sales_service.Cart()
    cart.add(catalog_service.find_for_sale(codigo), cantidad)
    return sales_service.checkout(cart, "efectivo", cart.total)


def test_por_defecto_no_se_exige_caja_abierta():
    assert Settings().require_open_register is False


def test_se_puede_vender_sin_abrir_caja(catalog):
    assert not cash_service.is_open()
    assert _vender().total == 40.0


def test_si_se_exige_caja_sigue_bloqueando(catalog, monkeypatch):
    monkeypatch.setattr(get_settings(), "require_open_register", True)
    with pytest.raises(CashError):
        _vender()


def test_cierre_sin_conteo_congela_lo_esperado_y_no_inventa_conteo(caja):
    _vender()  # 2 × 20 en efectivo
    turno = cash_service.close_session(None)
    assert turno.status == STATUS_CLOSED and not turno.is_open
    assert turno.counted_amount is None
    assert turno.expected_amount == 40.0  # fondo 0 + 40 de ventas
    assert turno.uncounted is True
    assert turno.difference == 0.0
    with session_scope() as db:
        assert db.query(CashSession).one().counted_amount is None  # NULL en la base, no 0


def test_un_cierre_contado_no_es_sin_conteo(caja):
    assert cash_service.close_session(0.0).uncounted is False  # contar cero es contar: es un faltante enorme


def test_el_conteo_invalido_se_sigue_rechazando(caja):
    for malo in (-1.0, float("nan"), float("inf")):
        with pytest.raises(CashError):
            cash_service.close_session(malo)
    assert cash_service.is_open()


def test_cerrar_sin_caja_abierta_falla_igual(catalog):
    with pytest.raises(CashError, match="No hay ninguna caja abierta"):
        cash_service.close_session(None)


def test_el_cierre_sin_conteo_deja_rastro_en_la_auditoria(caja):
    from zyra.data.models.audit import AUDIT_CASH_CLOSE

    cash_service.close_session(None)
    eventos = audit_service.history(action=AUDIT_CASH_CLOSE)
    assert any("sin conteo" in e.detail.lower() for e in eventos)


def test_los_cierres_sin_conteo_no_cuentan_como_diferencia(caja):
    _vender()
    cash_service.close_session(None)
    assert cash_service.sessions_with_difference() == []
    cash_service.open_session(100.0)
    cash_service.close_session(90.0)  # este sí contó y faltan 10
    [mala] = cash_service.sessions_with_difference()
    assert mala.difference == -10.0


def test_el_historial_distingue_sin_conteo(caja):
    cash_service.close_session(None)
    [fila] = cash_service.session_history()
    assert fila.uncounted


def test_el_dialogo_cierra_sin_contar(caja, qapp):
    from zyra.ui.dialogs import CloseRegisterDialog

    dialogo = CloseRegisterDialog()
    dialogo.btn_skip.click()
    assert dialogo.result_session is not None and dialogo.result_session.uncounted
    assert not cash_service.is_open()


def test_sin_exigir_caja_el_tablero_no_avisa_que_esta_cerrada(catalog):
    from zyra.services import dashboard_service
    from zyra.services.dashboard_service import PERIOD_TODAY

    datos = dashboard_service.load(PERIOD_TODAY)
    assert not datos.register_open
    assert "caja_cerrada" not in {a.key for a in datos.alerts}
