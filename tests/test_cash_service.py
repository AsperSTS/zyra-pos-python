"""Turno de caja y corte.

Lo que estas pruebas protegen: que el corte diga la verdad. Un corte que sale
descuadrado siempre acaba ignorado, y entonces no sirve de nada.
"""

from __future__ import annotations

import pytest

from zyra.data.models.cash import CASH_IN, CASH_OUT
from zyra.services import auth_service, cash_service, catalog_service, sales_service
from zyra.services.auth_service import PermissionDenied
from zyra.services.cash_service import CashError
from zyra.services.sales_service import Cart


def _vender(barcode: str, cantidad: float = 1.0, metodo: str = "efectivo") -> None:
    carrito = Cart()
    carrito.add(catalog_service.find_by_code(barcode), cantidad)
    sales_service.checkout(carrito, metodo, 100_000.0)


@pytest.fixture()
def caja(catalog):
    """Catálogo cargado y caja abierta con $500 de fondo."""
    cash_service.open_session(500.0)
    return catalog


# ── Abrir y cerrar ───────────────────────────────────────────────────────


def test_abrir_caja_registra_el_fondo(catalog):
    turno = cash_service.open_session(500.0)

    assert turno.is_open
    assert turno.opening_amount == 500.0
    assert turno.opened_by_name == "ADMIN"


def test_no_se_pueden_abrir_dos_cajas(caja):
    with pytest.raises(CashError, match="Ya hay una caja abierta"):
        cash_service.open_session(300.0)


def test_no_se_puede_cerrar_sin_caja_abierta(catalog):
    with pytest.raises(CashError, match="ninguna caja abierta"):
        cash_service.close_session(500.0)


def test_no_se_puede_vender_sin_caja_abierta(catalog, monkeypatch):
    """Si el negocio exige turno, una venta fuera de turno no cabría en ningún corte."""
    from zyra.config.settings import get_settings

    monkeypatch.setattr(get_settings(), "require_open_register", True)
    with pytest.raises(CashError, match="No hay una caja abierta"):
        _vender("1001")


def test_el_corte_cuadra_cuando_el_conteo_coincide(caja):
    _vender("1001", 2)  # 2 × 20 = 40 en efectivo

    turno = cash_service.close_session(540.0)

    assert turno.expected_amount == 540.0
    assert turno.difference == 0.0
    assert not turno.is_open


def test_el_corte_detecta_un_faltante(caja):
    _vender("1001", 2)  # 40 en efectivo, esperado 540

    turno = cash_service.close_session(500.0)

    assert turno.difference == -40.0


def test_el_corte_detecta_un_sobrante(caja):
    _vender("1001", 2)

    turno = cash_service.close_session(560.0)

    assert turno.difference == 20.0


# ── Qué cuenta como efectivo ─────────────────────────────────────────────


def test_la_venta_con_tarjeta_no_entra_al_efectivo(caja):
    """Sumarla haría que todos los cortes salieran con faltante."""
    _vender("1001", 2, metodo="tarjeta")

    turno = cash_service.close_session(500.0)

    assert turno.card_sales == 40.0
    assert turno.cash_sales == 0.0
    assert turno.expected_amount == 500.0
    assert turno.difference == 0.0


def test_el_fiado_no_entra_al_efectivo(caja):
    carrito = Cart()
    carrito.add(catalog_service.find_by_code("1001"), 2)
    sales_service.checkout(carrito, "fiado", 0.0, customer_name="DOÑA MARY")

    turno = cash_service.close_session(500.0)

    assert turno.other_sales == 40.0
    assert turno.expected_amount == 500.0


def test_el_desglose_separa_los_metodos(caja):
    _vender("1001", 1)                      # 20 efectivo
    _vender("1002", 1, metodo="tarjeta")    # 15 tarjeta

    turno = cash_service.close_session(520.0)

    assert turno.cash_sales == 20.0
    assert turno.card_sales == 15.0
    assert turno.ticket_count == 2
    assert turno.total_sales == 35.0


# ── Movimientos de efectivo ──────────────────────────────────────────────


def test_una_salida_baja_el_efectivo_esperado(caja):
    _vender("1001", 2)  # +40

    cash_service.register_movement(100.0, CASH_OUT, "Pago al proveedor de refrescos")
    turno = cash_service.close_session(440.0)

    assert turno.cash_out == 100.0
    assert turno.expected_amount == 440.0
    assert turno.difference == 0.0


def test_una_entrada_sube_el_efectivo_esperado(caja):
    cash_service.register_movement(200.0, CASH_IN, "Cambio que trajo el dueño")

    turno = cash_service.close_session(700.0)

    assert turno.cash_in == 200.0
    assert turno.expected_amount == 700.0


def test_un_movimiento_exige_motivo(caja):
    """Sin motivo, un retiro es indistinguible de un faltante."""
    with pytest.raises(CashError, match="motivo"):
        cash_service.register_movement(100.0, CASH_OUT, "")


def test_un_movimiento_no_acepta_monto_cero(caja):
    with pytest.raises(CashError, match="mayor a cero"):
        cash_service.register_movement(0.0, CASH_OUT, "Algo")


def test_los_movimientos_quedan_en_el_corte(caja):
    cash_service.register_movement(50.0, CASH_OUT, "Compra de bolsas")
    cash_service.register_movement(30.0, CASH_IN, "Abono de fiado viejo")

    turno = cash_service.close_session(480.0)

    assert len(turno.movements) == 2
    motivos = {m.reason for m in turno.movements}
    assert "Compra de bolsas" in motivos
    assert all(m.user_name == "ADMIN" for m in turno.movements)


# ── Permisos ─────────────────────────────────────────────────────────────


def test_el_cajero_puede_abrir_y_cerrar_su_turno(catalog):
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    turno = cash_service.open_session(300.0)
    assert turno.opened_by_name == "JUANA"
    cash_service.close_session(300.0)


def test_el_cajero_no_puede_mover_efectivo(caja):
    """Sacar dinero del cajón es del administrador."""
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    with pytest.raises(PermissionDenied):
        cash_service.register_movement(100.0, CASH_OUT, "Un motivo")


def test_el_cajero_no_puede_ver_los_cortes_pasados(caja):
    cash_service.close_session(500.0)
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()
    auth_service.login("JUANA", "5678")

    with pytest.raises(PermissionDenied):
        cash_service.session_history()


# ── Consulta ─────────────────────────────────────────────────────────────


def test_el_esperado_se_puede_ver_antes_de_contar(caja):
    _vender("1001", 3)  # +60

    assert cash_service.expected_now() == 560.0


def test_se_listan_los_cortes_descuadrados(caja):
    _vender("1001", 1)
    cash_service.close_session(500.0)  # faltan 20
    cash_service.open_session(500.0)
    cash_service.close_session(500.0)  # cuadra

    descuadrados = cash_service.sessions_with_difference()

    assert len(descuadrados) == 1
    assert descuadrados[0].difference == -20.0


def test_el_corte_se_congela_al_cerrar(caja):
    """Corregir una venta mañana no debe cambiar el corte de hoy."""
    _vender("1001", 2)
    turno = cash_service.close_session(540.0)
    esperado_original = turno.expected_amount

    cash_service.open_session(0.0)
    _vender("1001", 5)

    relectura = cash_service.get_session(turno.id)
    assert relectura.expected_amount == esperado_original
