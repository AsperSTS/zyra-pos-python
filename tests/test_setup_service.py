"""Primer arranque y recuperación del PIN.

Lo que protegen: que el alta del dueño sólo exista con la base vacía (si no,
cualquiera "reinstala" al dueño y se queda con el negocio) y que la
recuperación de PIN no sirva para adivinar contraseñas.
"""

from __future__ import annotations

import pytest

from zyra.config.settings import get_settings
from zyra.data.models.users import ROLE_OWNER
from zyra.services import auth_service, setup_service
from zyra.services.auth_service import AccountLocked, AuthError, WeakPin
from zyra.services.setup_service import SetupError

DATOS = {
    "business_name": "Abarrotes La Esperanza",
    "name": "rosa",
    "email": "Rosa@Ejemplo.com ",
    "password": "tienda2026",
    "pin": "5829",
}


def test_base_nueva_pide_asistente(db):
    assert setup_service.is_first_run() is True


def test_crear_dueno_deja_la_sesion_abierta(db):
    sesion = setup_service.create_owner(**DATOS)

    assert sesion.name == "ROSA"
    assert sesion.role == ROLE_OWNER
    assert auth_service.can("restaurar_respaldo")
    assert setup_service.is_first_run() is False


def test_el_nombre_del_negocio_queda_guardado(db):
    setup_service.create_owner(**DATOS)

    assert get_settings().business_name == "Abarrotes La Esperanza"


def test_con_dueno_ya_no_se_crea_el_admin_por_defecto(db):
    setup_service.create_owner(**DATOS)

    assert auth_service.ensure_default_admin() is False
    assert auth_service.needs_initial_setup() is False


def test_no_se_puede_crear_un_segundo_dueno(db):
    """El asistente no es una puerta trasera para quedarse con el negocio."""
    setup_service.create_owner(**DATOS)
    auth_service.logout()

    with pytest.raises(SetupError):
        setup_service.create_owner(**{**DATOS, "name": "INTRUSO", "email": "otro@ejemplo.com"})


def test_tampoco_si_ya_existe_el_admin_por_defecto(db):
    auth_service.ensure_default_admin()

    with pytest.raises(SetupError):
        setup_service.create_owner(**DATOS)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("business_name", "  "),
        ("name", ""),
        ("email", "rosa-sin-arroba"),
        ("password", "corta1"),
        ("password", "sololetras"),
        ("password", "12345678"),
    ],
)
def test_valida_los_datos(db, campo, valor):
    with pytest.raises(SetupError):
        setup_service.create_owner(**{**DATOS, campo: valor})
    assert setup_service.is_first_run()


def test_la_contrasena_no_puede_ser_el_nombre(db):
    with pytest.raises(SetupError):
        setup_service.create_owner(**{**DATOS, "name": "rosa2026x", "password": "rosa2026x"})


def test_rechaza_pin_obvio(db):
    with pytest.raises(WeakPin):
        setup_service.create_owner(**{**DATOS, "pin": "1234"})


# ── Recuperar PIN ────────────────────────────────────────────────────────


@pytest.fixture()
def dueno(db):
    setup_service.create_owner(**DATOS)
    auth_service.logout()


def test_recuperar_pin_con_correo_y_contrasena(dueno):
    nombre = setup_service.recover_pin("ROSA@ejemplo.com", "tienda2026", "7391")

    assert nombre == "ROSA"
    assert auth_service.login("ROSA", "7391").name == "ROSA"


def test_contrasena_incorrecta_no_cambia_el_pin(dueno):
    with pytest.raises(AuthError, match="Correo o contraseña incorrectos"):
        setup_service.recover_pin("rosa@ejemplo.com", "otra2026", "7391")

    assert auth_service.login("ROSA", "5829")


def test_correo_inexistente_da_el_mismo_mensaje(dueno):
    with pytest.raises(AuthError, match="Correo o contraseña incorrectos"):
        setup_service.recover_pin("nadie@ejemplo.com", "tienda2026", "7391")


def test_se_bloquea_tras_varios_intentos(dueno):
    for _ in range(setup_service.MAX_RECOVERY_ATTEMPTS):
        with pytest.raises(AuthError):
            setup_service.recover_pin("rosa@ejemplo.com", "mala2026", "7391")

    with pytest.raises(AccountLocked):
        setup_service.recover_pin("rosa@ejemplo.com", "tienda2026", "7391")


def test_el_enlace_de_recuperacion_solo_si_hay_contrasena(db):
    auth_service.ensure_default_admin()  # base vieja: ADMIN sin correo
    assert setup_service.can_recover_pin() is False


def test_con_dueno_si_se_puede_recuperar(dueno):
    assert setup_service.can_recover_pin() is True


def test_fallo_al_guardar_configuracion_no_deja_dueno_parcial(db, monkeypatch):
    from zyra.config.settings import Settings

    before = get_settings().business_name

    def fail(*args):
        raise OSError("Disco lleno")

    monkeypatch.setattr(Settings, "save", fail)
    with pytest.raises(OSError):
        setup_service.create_owner(**DATOS)
    assert setup_service.is_first_run()
    assert get_settings().business_name == before
    assert auth_service.current() is None


def test_dos_asistentes_crean_solo_un_dueno(db, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from zyra.data.models import User

    barrier = threading.Barrier(2)
    original = setup_service.validate_password

    def validate(*args, **kwargs):
        original(*args, **kwargs)
        barrier.wait(timeout=5)

    monkeypatch.setattr(setup_service, "validate_password", validate)

    def create(index):
        try:
            return setup_service.create_owner(**{**DATOS, "name": f"DUENO {index}",
                "email": f"dueno{index}@ejemplo.com", "business_name": f"NEGOCIO {index}"})
        except SetupError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, [1, 2]))
    assert sum(result is not None for result in results) == 1
    with db.session() as session:
        owner = session.query(User).one()
        assert get_settings().business_name == f"NEGOCIO {owner.name[-1]}"


def test_correo_largo_tambien_bloquea_recuperacion(db):
    email = "r" * 60 + "@" + "a" * 60 + ".ejemplo.com"
    setup_service.create_owner(**{**DATOS, "email": email})
    auth_service.logout()
    for _ in range(setup_service.MAX_RECOVERY_ATTEMPTS):
        with pytest.raises(AuthError):
            setup_service.recover_pin(email, "mala2026", "7391")
    with pytest.raises(AccountLocked):
        setup_service.recover_pin(email, DATOS["password"], "7391")


def test_fallo_del_commit_revierte_configuracion_y_usuario(db):
    from sqlalchemy import event

    settings = get_settings()
    settings.save()
    before = settings._path.read_bytes()
    old_name = settings.business_name

    def fail(_session):
        raise OSError("Confirmación fallida")

    event.listen(db.Session, "before_commit", fail)
    try:
        with pytest.raises(OSError):
            setup_service.create_owner(**DATOS)
    finally:
        event.remove(db.Session, "before_commit", fail)
    assert setup_service.is_first_run()
    assert settings.business_name == old_name
    assert settings._path.read_bytes() == before
    assert auth_service.current() is None


@pytest.mark.parametrize("role,active", [("cajero", True), ("admin", False), ("admin", True)])
def test_recuperacion_restringida_a_administradores_activos(dueno, db, role, active):
    from zyra.data.models import User

    auth_service.login("ROSA", "5829")
    uid = auth_service.create_user("LUIS", "7391", role, "luis@ejemplo.com", "empleado2026")
    with db.session() as session:
        session.get(User, uid).active = active
    auth_service.logout()
    if role == "admin" and active:
        assert setup_service.recover_pin("luis@ejemplo.com", "empleado2026", "9462") == "LUIS"
    else:
        with pytest.raises(AuthError, match="Correo o contraseña incorrectos"):
            setup_service.recover_pin("luis@ejemplo.com", "empleado2026", "9462")
        with db.session() as session:
            assert session.get(User, uid).check_pin("7391")


def test_fallo_de_auditoria_no_cambia_pin(dueno, db):
    from sqlalchemy import event

    from zyra.data.models import AuditEntry, User
    from zyra.data.models.audit import AUDIT_USER_PIN

    with db.session() as session:
        original_count = session.query(AuditEntry).count()

    def fail(_connection, _cursor, statement, params, _context, _many):
        if statement.startswith("INSERT INTO audit_log") and AUDIT_USER_PIN in params:
            raise OSError("Auditoría no disponible")

    event.listen(db.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OSError):
            setup_service.recover_pin("rosa@ejemplo.com", "tienda2026", "7391")
    finally:
        event.remove(db.engine, "before_cursor_execute", fail)
    with db.session() as session:
        user = session.query(User).one()
        assert user.check_pin("5829") and not user.check_pin("7391")
        assert session.query(AuditEntry).count() == original_count


def test_intentos_concurrentes_no_superan_el_bloqueo(dueno, db):
    from concurrent.futures import ThreadPoolExecutor

    from zyra.data.models import AuditEntry
    from zyra.data.models.audit import AUDIT_LOGIN_FAILED

    def recover(_index):
        try:
            setup_service.recover_pin("rosa@ejemplo.com", "mala2026", "7391")
        except AccountLocked:
            return "locked"
        except AuthError:
            return "failed"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(recover, range(4)))
    assert sorted(results) == ["failed", "failed", "failed", "locked"]
    with db.session() as session:
        assert session.query(AuditEntry).filter_by(action=AUDIT_LOGIN_FAILED,
            user_name="RECUPERAR:rosa@ejemplo.com").count() == setup_service.MAX_RECOVERY_ATTEMPTS


@pytest.mark.parametrize("field,value", [("password", "a1" * 129), ("email", "a" * 255),
    ("name", 123), ("business_name", None), ("full_name", []), ("pin", 5829)])
def test_entradas_invalidas_no_mutan_el_alta(db, field, value):
    with pytest.raises(SetupError):
        setup_service.create_owner(**{**DATOS, field: value})
    assert setup_service.is_first_run()
