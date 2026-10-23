"""Roles y permisos.

El caso central: un cajero no debe poder mover el inventario hacia arriba.
"""

from __future__ import annotations

import pytest

from zyra.data.models.users import ROLE_ADMIN, ROLE_CASHIER
from zyra.services import auth_service
from zyra.services.auth_service import (
    AuthError,
    PermissionDenied,
    WeakPin,
)


@pytest.fixture()
def admin(db):
    auth_service.ensure_default_admin()
    yield auth_service.login("ADMIN", "1234")
    auth_service.logout()


@pytest.fixture()
def cashier(admin):
    auth_service.create_user("JUANA", "5678", ROLE_CASHIER)
    auth_service.logout()
    yield auth_service.login("JUANA", "5678")
    auth_service.logout()


def test_admin_por_defecto_se_crea_una_sola_vez(db):
    assert auth_service.ensure_default_admin() is True
    assert auth_service.ensure_default_admin() is False


def test_login_correcto(admin):
    assert admin.name == "ADMIN"
    assert admin.role == ROLE_ADMIN
    assert admin.is_admin


def test_login_es_insensible_a_mayusculas(db):
    auth_service.ensure_default_admin()
    assert auth_service.login("admin", "1234").name == "ADMIN"


def test_pin_incorrecto(db):
    auth_service.ensure_default_admin()
    with pytest.raises(AuthError, match="incorrectos"):
        auth_service.login("ADMIN", "0000")


def test_usuario_inexistente_da_el_mismo_error_que_pin_malo(db):
    """No debe revelar qué usuarios existen."""
    auth_service.ensure_default_admin()
    with pytest.raises(AuthError, match="incorrectos"):
        auth_service.login("NOEXISTE", "1234")


def test_el_pin_no_se_guarda_en_claro(db):
    from zyra.data.database import session_scope
    from zyra.data.models import User

    auth_service.ensure_default_admin()
    with session_scope() as session:
        user = session.query(User).first()
        assert "1234" not in user.pin_hash
        assert len(user.pin_hash) == 64


def test_cajero_no_puede_mover_inventario(cashier):
    assert cashier.can("vender")
    assert not cashier.can("entrada_stock")
    with pytest.raises(PermissionDenied, match="no puede realizar"):
        auth_service.require("entrada_stock")


def test_cajero_si_puede_dar_de_alta_en_la_caja(cashier):
    """Si no pudiera, tendría que cobrar por fuera lo que llega sin código."""
    assert cashier.can("alta_rapida_producto")
    auth_service.require("alta_rapida_producto")


def test_sin_sesion_no_se_puede_nada(db):
    auth_service.logout()
    with pytest.raises(PermissionDenied, match="iniciar sesión"):
        auth_service.require("vender")


def test_el_pin_debe_ser_de_cuatro_digitos(admin):
    for bad in ("123", "12345", "abcd", ""):
        with pytest.raises(AuthError, match="4 dígitos"):
            auth_service.create_user("PRUEBA", bad)


def test_rechaza_pines_obvios(admin):
    """1234 y 0000 son los primeros que probaría cualquiera."""
    for weak in ("0000", "1234", "1111", "4321"):
        with pytest.raises(WeakPin, match="probaría"):
            auth_service.create_user("PRUEBA", weak)


def test_no_se_puede_desactivar_al_unico_admin(admin):
    with pytest.raises(AuthError, match="único administrador"):
        auth_service.set_active(admin.user_id, False)


def test_cajero_no_puede_crear_usuarios(cashier):
    with pytest.raises(PermissionDenied):
        auth_service.create_user("OTRO", "1111")


def test_cambiar_el_propio_pin_exige_el_actual(cashier):
    with pytest.raises(AuthError, match="PIN actual"):
        auth_service.change_pin(cashier.user_id, "8306", current_pin="0000")

    auth_service.change_pin(cashier.user_id, "8306", current_pin="5678")
    auth_service.logout()
    assert auth_service.login("JUANA", "8306").name == "JUANA"


def test_setup_inicial_detecta_pin_por_defecto(db):
    auth_service.ensure_default_admin()
    assert auth_service.needs_initial_setup() is True

    auth_service.login("ADMIN", "1234")
    auth_service.change_pin(auth_service.current_user_id(), "7391", current_pin="1234")
    assert auth_service.needs_initial_setup() is False


# ── El dueño cuenta como administrador ───────────────────────────────────


def _crear_dueno(nombre="DUEÑA", pin="7391"):
    from zyra.data.database import session_scope
    from zyra.data.models import User
    from zyra.data.models.users import ROLE_OWNER

    with session_scope() as db:
        dueno = User(name=nombre, role=ROLE_OWNER)
        dueno.set_pin(pin)
        db.add(dueno)
        db.flush()
        return dueno.id


def test_la_sesion_del_dueno_es_de_administrador(db):
    _crear_dueno()

    sesion = auth_service.login("DUEÑA", "7391")

    assert sesion.is_admin


def test_si_hay_dueno_no_se_crea_el_admin_por_defecto(db):
    """Con dueño registrado, un ADMIN/1234 extra sería una puerta trasera."""
    _crear_dueno()

    assert auth_service.ensure_default_admin() is False


def test_no_se_puede_desactivar_al_ultimo_con_acceso_total(db):
    """Con un dueño y ningún admin, desactivarlo dejaría la app sin nadie."""
    dueno_id = _crear_dueno()
    auth_service.login("DUEÑA", "7391")

    with pytest.raises(AuthError, match="único administrador"):
        auth_service.set_active(dueno_id, False)


def test_el_dueno_cambia_el_pin_de_un_empleado_sin_saber_el_actual(db):
    _crear_dueno()
    auth_service.login("DUEÑA", "7391")
    cajero = auth_service.create_user("PEDRO", "5678")

    auth_service.change_pin(cajero, "8264")

    auth_service.logout()
    assert auth_service.login("PEDRO", "8264").name == "PEDRO"


# ── Alta con correo y contraseña (para recuperar el PIN) ─────────────────


def test_admin_con_correo_y_contrasena_puede_recuperar_su_pin(admin):
    from zyra.services import setup_service

    auth_service.create_user("MARISOL", "5829", ROLE_ADMIN, email="Marisol@Ejemplo.com", password="gerencia2026")
    auth_service.logout()

    assert setup_service.recover_pin("marisol@ejemplo.com", "gerencia2026", "7391") == "MARISOL"
    assert auth_service.login("MARISOL", "7391").is_admin


def test_no_se_repite_el_correo(admin):
    auth_service.create_user("MARISOL", "5829", ROLE_ADMIN, email="jefa@ejemplo.com", password="gerencia2026")

    with pytest.raises(AuthError, match="correo"):
        auth_service.create_user("PATRICIA", "5830", ROLE_ADMIN, email="JEFA@ejemplo.com", password="gerencia2026")


def test_contrasena_sin_correo_no_sirve(admin):
    with pytest.raises(AuthError, match="correo"):
        auth_service.create_user("PATRICIA", "5830", ROLE_ADMIN, password="gerencia2026")


def test_correo_invalido(admin):
    with pytest.raises(AuthError, match="correo"):
        auth_service.create_user("PATRICIA", "5830", ROLE_ADMIN, email="sin-arroba")


def test_el_cajero_no_necesita_correo(admin):
    identificador = auth_service.create_user("PEDRO", "5831", ROLE_CASHIER)

    assert identificador > 0
