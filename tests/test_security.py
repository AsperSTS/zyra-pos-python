"""Seguridad: bloqueo por intentos, auditoría y expiración de sesión.

Estas pruebas describen contra qué protege la app: un empleado que se lleva
mercancía y cuadra el inventario, alguien que prueba PINs, y una caja que se
queda con la sesión abierta.
"""

from __future__ import annotations

import datetime as _dt

import pytest

from zyra.data.models.audit import (
    AUDIT_LOGIN,
    AUDIT_LOGIN_FAILED,
    AUDIT_STOCK_ADJUST,
    AUDIT_STOCK_ENTRY,
)
from zyra.services import audit_service, auth_service, stock_service
from zyra.services.auth_service import AccountLocked

# ── Bloqueo por fuerza bruta ─────────────────────────────────────────────


def test_se_bloquea_tras_cinco_intentos(db):
    auth_service.ensure_default_admin()

    for _ in range(auth_service.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("ADMIN", "0000")

    # El sexto no dice "PIN incorrecto": dice que está bloqueado.
    with pytest.raises(AccountLocked, match="Espera"):
        auth_service.login("ADMIN", "0000")


def test_el_bloqueo_aguanta_aunque_el_pin_sea_correcto(db):
    """Si no, bastaría con seguir probando hasta acertar."""
    auth_service.ensure_default_admin()
    for _ in range(auth_service.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("ADMIN", "0000")

    with pytest.raises(AccountLocked):
        auth_service.login("ADMIN", "1234")


def test_avisa_cuando_quedan_pocos_intentos(db):
    auth_service.ensure_default_admin()
    for _ in range(3):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("ADMIN", "0000")

    with pytest.raises(auth_service.AuthError, match="Te quedan 1 intentos"):
        auth_service.login("ADMIN", "0000")


def test_un_acceso_correcto_limpia_los_intentos(db):
    """Los dedazos del propio dueño no deben acumularse hacia el bloqueo."""
    auth_service.ensure_default_admin()
    for _ in range(3):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("ADMIN", "0000")

    auth_service.login("ADMIN", "1234")
    auth_service.logout()

    assert audit_service.recent_failures("ADMIN", auth_service.LOCKOUT_MINUTES) == 0
    auth_service.login("ADMIN", "1234")


def test_el_bloqueo_es_por_usuario(db):
    """Bloquear a un cajero no debe dejar fuera al dueño."""
    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    auth_service.create_user("JUANA", "5678")
    auth_service.logout()

    for _ in range(auth_service.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth_service.AuthError):
            auth_service.login("JUANA", "0000")

    with pytest.raises(AccountLocked):
        auth_service.login("JUANA", "5678")
    assert auth_service.login("ADMIN", "1234").is_admin


# ── Auditoría ────────────────────────────────────────────────────────────


def test_el_acceso_queda_registrado(db):
    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")

    entradas = audit_service.history()

    assert any(e.action == AUDIT_LOGIN and e.user_name == "ADMIN" for e in entradas)


def test_los_intentos_fallidos_quedan_registrados(db):
    auth_service.ensure_default_admin()
    with pytest.raises(auth_service.AuthError):
        auth_service.login("ADMIN", "0000")

    fallidos = [e for e in audit_service.history() if e.action == AUDIT_LOGIN_FAILED]

    assert len(fallidos) == 1
    assert fallidos[0].user_name == "ADMIN"


def test_el_movimiento_de_inventario_queda_firmado(catalog):
    """El registro que responde '¿quién movió el stock?'."""
    producto = catalog.find_by_code("1001")

    stock_service.register_entry(producto.id, quantity=50, unit_cost=11.0)

    entradas = [e for e in audit_service.history() if e.action == AUDIT_STOCK_ENTRY]
    assert len(entradas) == 1
    assert entradas[0].user_name == "ADMIN"
    assert "REFRESCO" in entradas[0].detail
    assert entradas[0].target_id == producto.id


def test_el_ajuste_de_inventario_se_marca_como_sensible(catalog):
    """Un ajuste manual es indistinguible de una merma real: hay que revisarlo."""
    producto = catalog.find_by_code("1001")

    stock_service.adjust_stock(producto.id, counted=3.0)

    sensibles = audit_service.history(only_sensitive=True)
    ajustes = [e for e in sensibles if e.action == AUDIT_STOCK_ADJUST]
    assert len(ajustes) == 1
    assert ajustes[0].sensitive
    assert "10 → 3" in ajustes[0].detail


def test_la_bitacora_conserva_el_nombre_aunque_el_usuario_se_desactive(db):
    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    user_id = auth_service.create_user("TEMPORAL", "8264")
    auth_service.set_active(user_id, False)

    entradas = audit_service.history()

    assert any("TEMPORAL" in e.detail for e in entradas)


def test_auditar_nunca_tumba_la_operacion(catalog, monkeypatch):
    """Si la bitácora falla, la venta debe completarse igual."""

    def explota(*args, **kwargs):
        raise RuntimeError("disco lleno")

    monkeypatch.setattr(audit_service, "session_scope", explota)
    producto = catalog.find_by_code("1001")

    entrada = stock_service.register_entry(producto.id, quantity=5)

    assert entrada.stock_after == 15.0


# ── Expiración de sesión ─────────────────────────────────────────────────


def test_la_sesion_no_expira_por_defecto(db, monkeypatch):
    """Cerrar la sesión cada rato es tedioso y no protegía gran cosa.

    El control real es el corte de caja. Esto queda como opción para quien
    tenga la caja en un lugar expuesto.
    """
    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    monkeypatch.setattr(
        auth_service, "_last_activity", _dt.datetime.now() - _dt.timedelta(hours=8)
    )

    assert not auth_service.is_expired()


def test_la_sesion_expira_si_se_configura(db, monkeypatch):
    """El cajero se va a comer y deja la caja abierta."""
    from zyra.config.settings import get_settings

    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    monkeypatch.setattr(get_settings(), "session_timeout_minutes", 15)
    assert not auth_service.is_expired()

    monkeypatch.setattr(
        auth_service, "_last_activity", _dt.datetime.now() - _dt.timedelta(minutes=30)
    )

    assert auth_service.is_expired()


def test_la_actividad_reinicia_el_contador(db, monkeypatch):
    from zyra.config.settings import get_settings

    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    monkeypatch.setattr(get_settings(), "session_timeout_minutes", 15)
    monkeypatch.setattr(
        auth_service, "_last_activity", _dt.datetime.now() - _dt.timedelta(minutes=30)
    )
    assert auth_service.is_expired()

    auth_service.touch()

    assert not auth_service.is_expired()


def test_el_timeout_se_puede_desactivar(db, monkeypatch):
    """Cero significa nunca. Es el default."""
    from zyra.config.settings import get_settings

    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    monkeypatch.setattr(get_settings(), "session_timeout_minutes", 0)
    monkeypatch.setattr(
        auth_service, "_last_activity", _dt.datetime.now() - _dt.timedelta(hours=8)
    )

    assert not auth_service.is_expired()


def test_sin_sesion_nunca_esta_expirada(db):
    auth_service.logout()

    assert not auth_service.is_expired()


# ── Almacenamiento del PIN ───────────────────────────────────────────────


def test_dos_usuarios_con_el_mismo_pin_tienen_hash_distinto(db):
    """Sin sal, un vistazo a la tabla revelaría quién comparte PIN."""
    auth_service.ensure_default_admin()
    auth_service.login("ADMIN", "1234")
    auth_service.create_user("ANA", "8264")
    auth_service.create_user("BETO", "8264")

    from zyra.data.database import session_scope
    from zyra.data.models import User

    with session_scope() as db_session:
        ana = db_session.query(User).filter(User.name == "ANA").one()
        beto = db_session.query(User).filter(User.name == "BETO").one()
        assert ana.pin_hash != beto.pin_hash
        assert ana.pin_salt != beto.pin_salt
