"""Sesión, roles y permisos.

Modelo de seguridad, explícito: **esto protege contra un empleado deshonesto,
no contra un atacante técnico.** La base es un archivo SQLite en la misma PC;
quien tenga acceso al archivo y sepa SQL puede hacer lo que quiera. Lo que sí
consigue es que ajustar el inventario sin permiso deje de ser trivial y que
todo movimiento quede firmado.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass

from loguru import logger

from zyra.core.serialization import Serializable
from zyra.core.text import upper
from zyra.data.database import session_scope
from zyra.data.models.users import (
    PERMISSIONS,
    ROLE_ADMIN,
    ROLE_CASHIER,
    ROLE_LABELS,
    ROLE_OWNER,
    User,
)

#: Roles con acceso total. El dueño **es** administrador: comparar sólo contra
#: `"admin"` lo dejaba fuera de las reglas que protegen al último con acceso.
ADMIN_ROLES = (ROLE_OWNER, ROLE_ADMIN)

#: PIN del administrador que se crea en la primera ejecución. La app obliga a
#: cambiarlo antes de operar; ver `needs_initial_setup()`.
DEFAULT_ADMIN_PIN = "1234"
PIN_LENGTH = 4

#: Bloqueo por fuerza bruta. Un PIN de 4 dígitos son 10 000 combinaciones: sin
#: límite, probarlas todas a mano es cuestión de una tarde. Con esto, cinco
#: intentos cuestan cinco minutos de espera, lo que lleva el ataque a semanas.
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 5

#: PINs que no se aceptan: son los primeros que cualquiera probaría.
WEAK_PINS = frozenset(
    {"0000", "1111", "2222", "3333", "4444", "5555", "6666", "7777", "8888",
     "9999", "1234", "4321", "1212", "2580", "0123"}
)


class AuthError(Exception):
    """PIN incorrecto, usuario inactivo o permiso insuficiente."""


class PermissionDenied(AuthError):
    """El usuario actual no tiene permiso para esta acción."""


class AccountLocked(AuthError):
    """Demasiados intentos fallidos seguidos."""


class WeakPin(AuthError):
    """El PIN elegido es demasiado fácil de adivinar."""


@dataclass(frozen=True)
class Session(Serializable):
    """Usuario conectado. Inmutable: cambiar de usuario es crear otra sesión."""

    user_id: int
    name: str
    role: str
    started_at: _dt.datetime = _dt.datetime.min

    @property
    def is_admin(self) -> bool:
        return self.role in ADMIN_ROLES

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS.get(self.role, set())


_session: Session | None = None

#: Última actividad del usuario, para la expiración por inactividad. Se
#: mantiene aparte de `Session` porque `Session` es inmutable a propósito.
_last_activity: _dt.datetime | None = None


# ── Sesión ───────────────────────────────────────────────────────────────


def current() -> Session | None:
    return _session


def current_user_id() -> int | None:
    return _session.user_id if _session else None


def login(name: str, pin: str) -> Session:
    global _session, _last_activity
    from zyra.data.models.audit import (
        AUDIT_LOCKOUT,
        AUDIT_LOGIN,
        AUDIT_LOGIN_FAILED,
    )
    from zyra.services import audit_service

    name = upper(name)

    failures = audit_service.recent_failures(name, LOCKOUT_MINUTES)
    if failures >= MAX_FAILED_ATTEMPTS:
        audit_service.record(
            AUDIT_LOCKOUT,
            f"{failures} intentos fallidos en {LOCKOUT_MINUTES} minutos",
            user_name=name,
            user_id=0,
        )
        raise AccountLocked(
            f"Demasiados intentos fallidos. Espere {LOCKOUT_MINUTES} minutos "
            "antes de volver a intentar."
        )

    with session_scope() as db:
        user = (
            db.query(User).filter(User.name == name, User.active.is_(True)).first()
        )
        # Mismo mensaje si el usuario no existe o el PIN está mal: si dijera
        # "ese usuario no existe", cualquiera podría averiguar los nombres.
        if user is None or not user.check_pin(pin):
            logger.warning(f"Intento de acceso fallido para '{name}'")
            audit_service.record(
                AUDIT_LOGIN_FAILED,
                f"Intento {failures + 1} de {MAX_FAILED_ATTEMPTS}",
                user_name=name,
                user_id=0,
            )
            remaining = MAX_FAILED_ATTEMPTS - failures - 1
            if 0 < remaining <= 2:
                raise AuthError(
                    f"Usuario o PIN incorrectos. Quedan {remaining} intentos."
                )
            raise AuthError("Usuario o PIN incorrectos.")

        user.last_login = _dt.datetime.now()
        _session = Session(
            user_id=user.id,
            name=user.name,
            role=user.role,
            started_at=_dt.datetime.now(),
        )

    _last_activity = _dt.datetime.now()
    audit_service.record(AUDIT_LOGIN, f"Rol: {_session.role_label}")
    logger.info(f"Sesión iniciada: {_session.name} ({_session.role_label})")
    return _session


def logout() -> None:
    global _session, _last_activity
    if _session:
        from zyra.data.models.audit import AUDIT_LOGOUT
        from zyra.services import audit_service

        audit_service.record(AUDIT_LOGOUT)
        logger.info(f"Sesión cerrada: {_session.name}")
    _session = None
    _last_activity = None


# ── Expiración por inactividad ───────────────────────────────────────────


def touch() -> None:
    """Marca que hubo actividad. La llama la UI ante cualquier interacción."""
    global _last_activity
    if _session is not None:
        _last_activity = _dt.datetime.now()


def idle_minutes() -> float:
    if _last_activity is None:
        return 0.0
    return (_dt.datetime.now() - _last_activity).total_seconds() / 60


def is_expired() -> bool:
    """True si la sesión lleva demasiado tiempo inactiva.

    **Desactivado por defecto** (`session_timeout_minutes = 0`). Cerrar la
    sesión cada 15 minutos era tedioso y no protegía gran cosa: quien quisiera
    hacer algo indebido sólo tenía que volver a teclear el PIN.

    El control real es el corte de caja (`cash_service`): al cerrar el turno se
    cuenta el efectivo y la diferencia aparece el mismo día, con nombre y hora.
    Esto queda como opción para quien tenga la caja en un lugar expuesto.
    """
    if _session is None or _last_activity is None:
        return False
    try:
        from zyra.config.settings import get_settings

        limit = get_settings().session_timeout_minutes
    except Exception:
        limit = 0
    if limit <= 0:
        return False
    return idle_minutes() >= limit


def require(permission: str) -> Session:
    """Devuelve la sesión si tiene el permiso; si no, lanza PermissionDenied.

    Se llama desde los servicios, no sólo desde la UI: esconder un botón no es
    un control de acceso.
    """
    session = current()
    if session is None:
        raise PermissionDenied("Debe iniciar sesión.")
    if not session.can(permission):
        raise PermissionDenied(
            f"Su rol ({session.role_label}) no puede realizar esta acción. "
            "Solicítelo al administrador."
        )
    return session


def can(permission: str) -> bool:
    """Versión que no lanza, para habilitar/deshabilitar botones."""
    session = current()
    return bool(session and session.can(permission))


# ── Alta y administración de usuarios ────────────────────────────────────


def needs_initial_setup() -> bool:
    """True si no hay administrador, o si sigue con el PIN por defecto."""
    with session_scope() as db:
        admin = (
            db.query(User)
            .filter(User.role.in_(ADMIN_ROLES), User.active.is_(True))
            .first()
        )
        if admin is None:
            return True
        return admin.check_pin(DEFAULT_ADMIN_PIN)


def ensure_default_admin() -> bool:
    """Crea el administrador inicial si no hay ninguno. Devuelve True si lo creó.

    Se comprueba que exista un **administrador**, no que la tabla esté vacía:
    los datos demo siembran un cajero primero, y con la comprobación por conteo
    total nadie podría entrar nunca.
    """
    with session_scope() as db:
        if db.query(User).filter(User.role.in_(ADMIN_ROLES)).count() > 0:
            return False
        admin = User(name="ADMIN", role=ROLE_ADMIN)
        admin.set_pin(DEFAULT_ADMIN_PIN)
        db.add(admin)
    logger.warning(
        f"Administrador creado con PIN por defecto ({DEFAULT_ADMIN_PIN}). "
        "Cámbialo antes de usar la app en el negocio."
    )
    return True


def create_user(
    name: str,
    pin: str,
    role: str = ROLE_CASHIER,
    email: str = "",
    password: str = "",
) -> int:
    """Da de alta a alguien que va a usar la caja.

    `email` y `password` son opcionales y sólo tienen sentido para
    administradores: son los que les permiten **recuperar su PIN** solos
    (ver `setup_service.recover_pin`). Un cajero opera nada más con PIN.
    """
    require("gestionar_usuarios")
    validate_pin(pin)

    name = upper(name)
    email = (email or "").strip().lower()
    if not name:
        raise AuthError("El nombre es obligatorio.")
    if role not in PERMISSIONS:
        raise AuthError(f"Rol desconocido: {role}")
    if password and not email:
        raise AuthError("Para poner contraseña hace falta un correo.")
    if email:
        from zyra.data.models.users import is_valid_email

        if not is_valid_email(email):
            raise AuthError("Ese correo no parece válido. Revise que tenga @ y un dominio.")
        if password:
            from zyra.services import setup_service

            setup_service.validate_password(password, email=email, name=name)

    with session_scope() as db:
        if db.query(User).filter(User.name == name).first():
            raise AuthError(f"Ya existe un usuario llamado {name}.")
        if email and db.query(User).filter(User.email == email).first():
            raise AuthError(f"Ya hay un usuario con el correo {email}.")
        user = User(name=name, role=role, email=email or None)
        user.set_pin(pin)
        if password:
            user.set_password(password)
        db.add(user)
        db.flush()
        new_id = user.id

    from zyra.data.models.audit import AUDIT_USER_CREATE
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_USER_CREATE, f"{name} como {ROLE_LABELS.get(role, role)}",
        target_type="usuario", target_id=new_id,
    )
    logger.info(f"Usuario creado: {name} ({role})")
    return new_id


def change_pin(user_id: int, new_pin: str, current_pin: str | None = None) -> None:
    """Un administrador puede cambiar cualquier PIN. Los demás, sólo el propio
    y comprobando el actual."""
    validate_pin(new_pin)
    session = current()
    if session is None:
        raise PermissionDenied("Debe iniciar sesión.")

    is_self = session.user_id == user_id
    if not is_self and not session.is_admin:
        raise PermissionDenied("Sólo el administrador puede cambiar PINs ajenos.")

    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise AuthError("El usuario ya no existe.")
        if is_self and not session.is_admin:
            if current_pin is None or not user.check_pin(current_pin):
                raise AuthError("El PIN actual no es correcto.")
        user.set_pin(new_pin)
        target_name = user.name

    from zyra.data.models.audit import AUDIT_USER_PIN
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_USER_PIN,
        f"PIN de {target_name}" + ("" if is_self else " (cambiado por un administrador)"),
        target_type="usuario", target_id=user_id,
    )
    logger.info(f"PIN cambiado para {target_name}")


def update_user(
    user_id: int,
    *,
    name: str,
    full_name: str = "",
    email: str = "",
    phone: str = "",
    confirm_password: str,
) -> None:
    """Cambia los datos de una persona (nombre, correo, teléfono). Pide la contraseña de quien hace el cambio.

    Los datos de acceso (nombre de usuario y correo) son sensibles: se confirman con la contraseña de la cuenta que los
    cambia, no con el PIN de la caja. El PIN no se toca aquí (tiene su propia pantalla).
    """
    from zyra.core.text import clean
    from zyra.data.models.users import is_valid_email

    actor = require("gestionar_usuarios")
    with session_scope(write=True) as db:
        me = db.get(User, actor.user_id)
        if me is None or not me.has_password:
            raise AuthError("Su cuenta no tiene contraseña. Pida al dueño que la configure.")
        if not me.check_password(confirm_password or ""):
            raise AuthError("La contraseña no es correcta.")

        user = db.get(User, user_id)
        if user is None:
            raise AuthError("El usuario ya no existe.")
        new_name = upper(name)
        if not new_name:
            raise AuthError("El nombre de usuario es obligatorio.")
        clash = db.query(User.id).filter(User.name == new_name, User.id != user_id).first()
        if clash is not None:
            raise AuthError(f"Ya existe un usuario llamado {new_name.title()}.")
        new_email = (email or "").strip().lower()
        if new_email:
            if not is_valid_email(new_email):
                raise AuthError("Ese correo no parece válido. Revise que tenga @ y un dominio.")
            taken = db.query(User.id).filter(User.email == new_email, User.id != user_id).first()
            if taken is not None:
                raise AuthError("Ese correo ya está en uso por otro usuario.")
        elif user.role in ADMIN_ROLES and user.has_password:
            raise AuthError("Un dueño o administrador necesita correo para recuperar su PIN.")

        user.name = new_name
        user.email = new_email or None
        user.full_name = clean(full_name)
        user.phone = clean(phone)
        logger.info(f"Datos de {new_name.title()} actualizados por {actor.name.title()}")


def set_active(user_id: int, active: bool) -> None:
    """Desactivar en vez de borrar: sus ventas y movimientos siguen firmados."""
    require("gestionar_usuarios")
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise AuthError("El usuario ya no existe.")
        if user.role in ADMIN_ROLES and not active:
            remaining = (
                db.query(User)
                .filter(
                    User.role.in_(ADMIN_ROLES), User.active.is_(True), User.id != user_id
                )
                .count()
            )
            if remaining == 0:
                raise AuthError(
                    "No es posible desactivar al único administrador: "
                    "nadie podría volver a entrar."
                )
        user.active = active


@dataclass(frozen=True)
class UserRow(Serializable):
    id: int
    name: str
    role: str
    role_label: str
    active: bool
    last_login: _dt.datetime | None
    #: Sólo lo tienen los que pueden recuperar su PIN solos.
    email: str = ""


def user_details(user_id: int) -> dict[str, str]:
    """Datos editables de una persona, para llenar el formulario de edición."""
    require("gestionar_usuarios")
    with session_scope() as db:
        user = db.get(User, user_id)
        if user is None:
            raise AuthError("El usuario ya no existe.")
        return {
            "name": user.name,
            "full_name": user.full_name or "",
            "email": user.email or "",
            "phone": user.phone or "",
            "role": user.role,
        }


def list_users(include_inactive: bool = False) -> list[UserRow]:
    with session_scope() as db:
        query = db.query(User)
        if not include_inactive:
            query = query.filter(User.active.is_(True))
        return [
            UserRow(u.id, u.name, u.role, u.role_label, bool(u.active), u.last_login, u.email or "")
            for u in query.order_by(User.role, User.name).all()
        ]


def validate_pin(pin: str) -> None:
    """Lanza AuthError/WeakPin si el PIN no sirve. Pública: la usa el alta inicial."""
    if not pin or not pin.isdigit() or len(pin) != PIN_LENGTH:
        raise AuthError(f"El PIN debe ser de {PIN_LENGTH} dígitos.")
    if pin in WEAK_PINS:
        raise WeakPin(
            f"El PIN {pin} es de los primeros que alguien probaría. "
            "Elija otro que no sea una secuencia ni todos los dígitos iguales."
        )
