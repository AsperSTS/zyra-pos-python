"""Primer arranque y recuperación de acceso.

## Dos caminos al abrir Zyra por primera vez

1. **Empezar desde cero.** Se da de alta el negocio y la cuenta del **dueño**:
   nombre, correo, contraseña y PIN. Antes, la app creaba un `ADMIN` con PIN
   `1234` y confiaba en que alguien lo cambiara; en la práctica se quedaba así
   y cualquiera que conociera la app entraba como administrador.
2. **Traer un respaldo.** Para la computadora nueva: se restaura un
   `.zyrabak` y se entra con los usuarios de siempre.

Ambos caminos **sólo existen mientras la base no tenga usuarios**. Con un
usuario dado de alta, `create_owner` se niega: si no, cualquiera podría
"reinstalar" el dueño y quedarse con el negocio.

## Para qué sirve la contraseña

El PIN es de 4 dígitos porque se teclea todo el día. La contraseña es la llave
maestra del dueño: con correo y contraseña se recupera un PIN olvidado sin
depender de nadie. Se guarda con PBKDF2 y más iteraciones que el PIN.
"""

from __future__ import annotations

from hashlib import sha256

from loguru import logger

from zyra.core.text import clean, upper
from zyra.data.database import session_scope
from zyra.data.models import User
from zyra.data.models.users import MIN_PASSWORD_LENGTH, ROLE_OWNER, is_valid_email
from zyra.services import audit_service, auth_service
from zyra.services.auth_service import AuthError, Session

#: Intentos de recuperación antes de bloquear. Menos que el login: la
#: contraseña del dueño abre todo.
MAX_RECOVERY_ATTEMPTS = 3
RECOVERY_LOCKOUT_MINUTES = 15


class SetupError(AuthError):
    """Datos del alta inicial que no se pueden aceptar."""


def is_first_run() -> bool:
    """True si nadie se ha dado de alta: hay que mostrar el asistente."""
    with session_scope() as db:
        return db.query(User.id).first() is None


def validate_password(password: str, email: str = "", name: str = "") -> None:
    """Lanza SetupError si la contraseña es débil.

    Reglas cortas y explicables: al menos 8 caracteres, con letras y números,
    y que no sea el correo ni el nombre.
    """
    if not isinstance(password, str) or len(password) > 256:
        raise SetupError("La contraseña debe ser texto de hasta 256 caracteres.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SetupError(f"La contraseña debe tener al menos {MIN_PASSWORD_LENGTH} caracteres.")
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise SetupError("La contraseña debe tener letras y números.")
    lowered = password.lower()
    if email and lowered == email.strip().lower():
        raise SetupError("La contraseña no puede ser su correo.")
    if name and lowered == name.strip().lower():
        raise SetupError("La contraseña no puede ser su nombre.")


def create_owner(
    business_name: str,
    name: str,
    email: str,
    password: str,
    pin: str,
    full_name: str = "",
) -> Session:
    """Da de alta el negocio y a su dueño, y deja la sesión abierta."""
    _validate_text(business_name=business_name, name=name, email=email,
                   password=password, pin=pin, full_name=full_name)
    business_name = clean(business_name)
    name = upper(name)
    email = (email or "").strip().lower()

    if not business_name:
        raise SetupError("Escriba el nombre de su negocio.")
    if not name:
        raise SetupError("Escriba su nombre de usuario.")
    if not is_valid_email(email):
        raise SetupError("Ese correo no parece válido. Revise que tenga @ y un dominio.")
    validate_password(password, email=email, name=name)
    auth_service.validate_pin(pin)

    from zyra.config.settings import get_settings

    settings = get_settings()
    changed = saved = False
    try:
        with session_scope(write=True) as db:
            # Reservar el escritor ANTES de comprobar que no hay usuarios.
            if db.query(User.id).first() is not None:
                raise SetupError("Este negocio ya tiene usuarios. Ingrese con su usuario y PIN.")
            owner = User(name=name, role=ROLE_OWNER, email=email, full_name=clean(full_name))
            owner.set_pin(pin)
            owner.set_password(password)
            db.add(owner)
            db.flush()
            previous_name = settings.business_name
            changed = True
            settings.business_name = business_name
            settings.save()
            saved = True
    except Exception:
        if changed:
            settings.business_name = previous_name
            if saved:
                try:
                    settings.save()
                except Exception as exc:
                    logger.error("No se pudo revertir la configuración del alta inicial: {}", type(exc).__name__)
        raise

    session = auth_service.login(name, pin)

    from zyra.data.models.audit import AUDIT_USER_CREATE

    audit_service.record(AUDIT_USER_CREATE, f"{name} como dueño de {business_name} (primer arranque)")
    logger.info(f"Primer arranque: negocio '{business_name}', dueño {name}")
    return session


def recover_pin(email: str, password: str, new_pin: str) -> str:
    """Cambia el PIN de un dueño o administrador con su correo y contraseña.

    Devuelve el nombre de usuario, para preseleccionarlo en el login. El
    mensaje de error es el mismo si el correo no existe o la contraseña está
    mal: si no, serviría para averiguar qué correos hay.
    """
    from zyra.data.models.audit import (
        AUDIT_LOGIN,
        AUDIT_LOGIN_FAILED,
        AUDIT_USER_PIN,
        AuditEntry,
    )

    _validate_text(email=email, password=password, pin=new_pin)
    email = (email or "").strip().lower()
    key = f"RECUPERAR:{email}"
    # AuditEntry limita el identificador a 120 caracteres. Sin esto, correos
    # largos guardaban una clave distinta de la consultada y nunca bloqueaban.
    if len(key) > 120:
        key = "RECUPERAR:" + sha256(email.encode("utf-8")).hexdigest()

    auth_service.validate_pin(new_pin)

    with session_scope(write=True) as db:
        if audit_service.recent_failures(key, RECOVERY_LOCKOUT_MINUTES, db=db) >= MAX_RECOVERY_ATTEMPTS:
            raise auth_service.AccountLocked(
                f"Demasiados intentos. Espere {RECOVERY_LOCKOUT_MINUTES} minutos antes de volver a intentar."
            )
        user = (
            db.query(User)
            .filter(User.email == email, User.active.is_(True), User.role.in_(auth_service.ADMIN_ROLES))
            .first()
        )
        valid = user is not None and user.check_password(password)
        if not valid:
            db.add(AuditEntry(action=AUDIT_LOGIN_FAILED, detail="Recuperación de PIN",
                              user_name=key, user_id=0))
        else:
            user.set_pin(new_pin)
            user_id, name = user.id, user.name
            # El PIN y los registros se confirman juntos. Una auditoría fallida
            # revierte la recuperación, que también controla el bloqueo.
            db.add(AuditEntry(action=AUDIT_LOGIN, detail="Recuperación de PIN correcta",
                              user_name=key, user_id=user_id))
            db.add(AuditEntry(action=AUDIT_USER_PIN, detail=f"PIN de {name} recuperado con correo y contraseña",
                              target_type="usuario", target_id=user_id, user_id=user_id, user_name=name))
    if not valid:
        raise AuthError("Correo o contraseña incorrectos.")
    logger.info(f"PIN recuperado para {name}")
    return name


def _validate_text(**values: str) -> None:
    limits = {"business_name": 120, "name": 120, "email": 254,
              "password": 256, "pin": 4, "full_name": 200}
    for field, value in values.items():
        if not isinstance(value, str) or len(value) > limits[field]:
            raise SetupError("Los datos de la cuenta deben ser texto de longitud válida.")


def can_recover_pin() -> bool:
    """Hay algún dueño o administrador con correo y contraseña.

    Para no enseñar "¿Olvidaste tu PIN?" en bases viejas donde nadie tiene
    contraseña: el enlace llevaría a un formulario que nunca funcionaría.
    """
    with session_scope() as db:
        return (
            db.query(User.id)
            .filter(
                User.active.is_(True),
                User.role.in_(auth_service.ADMIN_ROLES),
                User.password_hash.isnot(None),
            )
            .first()
            is not None
        )
