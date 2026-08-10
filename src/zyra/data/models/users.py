"""Usuarios, roles y credenciales.

El caso que esto resuelve: el dueño captura la mercancía que entra; un empleado
no debe poder. Si el empleado puede ajustar el stock, puede irse llevando
mercancía poco a poco y "cuadrar" el inventario a mano — y no queda rastro.

## Dos credenciales, a propósito

| | Para qué | Quién |
|---|---|---|
| **Correo + contraseña** | Identidad de la cuenta: alta del negocio, recuperación, y el día que haya nube | Owner y administradores |
| **PIN de 4 dígitos** | Operación diaria y cambio rápido de usuario en la caja | Todos |

Una contraseña fuerte tecleada cincuenta veces al día acaba escrita en un papel
pegado al monitor. Un PIN de 4 dígitos como única credencial de la cuenta es
demasiado débil para recuperar el negocio. Cada una hace lo que sabe hacer.
"""

from __future__ import annotations

import hashlib
import re
import secrets

from sqlalchemy import Boolean, Column, DateTime, Integer, String

from zyra.data.base import Base, utcnow

#: El dueño del negocio. Puede todo, y no se puede desactivar ni degradar: es
#: quien responde por los datos.
ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_CASHIER = "cajero"

ROLE_LABELS = {
    ROLE_OWNER: "Dueño",
    ROLE_ADMIN: "Administrador",
    ROLE_CASHIER: "Cajero",
}

_ADMIN_PERMISSIONS = {
    "vender",
    "cobrar_fiado",
    "crear_fiado",
    "crear_credito",
    "alta_rapida_producto",
    "editar_producto",
    "entrada_stock",
    "cambiar_precio",
    "ver_reportes",
    "ver_insights",
    "registrar_gasto",
    "exportar",
    "gestionar_usuarios",
    "cancelar_venta",
    "imprimir_codigos",
    "abrir_caja",
    "cerrar_caja",
    "ver_cortes",
    "movimiento_caja",
    "configuracion",
    "respaldar",
}

#: Qué puede hacer cada rol. El cajero vende y cobra; todo lo que toca
#: inventario "hacia arriba" o dinero fuera de la venta es de administrador.
PERMISSIONS: dict[str, set[str]] = {
    # El dueño además puede restaurar respaldos y transferir la propiedad.
    ROLE_OWNER: _ADMIN_PERMISSIONS | {"restaurar_respaldo", "transferir_propiedad"},
    ROLE_ADMIN: set(_ADMIN_PERMISSIONS),
    ROLE_CASHIER: {
        "vender",
        "cobrar_fiado",
        "crear_fiado",
        # Puede dar de alta un producto que llegó sin código en plena venta:
        # negárselo lo obligaría a no cobrarlo o a cobrarlo "por fuera".
        "alta_rapida_producto",
        # Abre y cierra su propio turno; el corte lo revisa el administrador.
        "abrir_caja",
        "cerrar_caja",
    },
}

#: PBKDF2. Más iteraciones para la contraseña que para el PIN: la contraseña
#: protege la cuenta entera y se teclea una vez al día, no cincuenta.
PIN_ITERATIONS = 100_000
PASSWORD_ITERATIONS = 480_000

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
MIN_PASSWORD_LENGTH = 8


def hash_secret(secret: str, salt: str | None = None, iterations: int = PIN_ITERATIONS) -> tuple[str, str]:
    """PBKDF2-HMAC-SHA256. Devuelve (hash, sal)."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", secret.encode("utf-8"), salt.encode("utf-8"), iterations
    )
    return digest.hex(), salt


def verify_secret(secret: str, stored_hash: str, salt: str, iterations: int = PIN_ITERATIONS) -> bool:
    candidate, _ = hash_secret(secret, salt, iterations)
    # compare_digest, no ==: comparar hashes con == filtra información por el
    # tiempo que tarda en encontrar la primera diferencia.
    return secrets.compare_digest(candidate, stored_hash)


def is_valid_email(value: str) -> bool:
    return bool(EMAIL_PATTERN.match((value or "").strip()))


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)
    role = Column(String, default=ROLE_CASHIER, nullable=False)

    #: Identidad de la cuenta. Obligatorio para owner y administradores;
    #: opcional para cajeros, que operan sólo con PIN.
    email = Column(String, unique=True, nullable=True, index=True)
    password_hash = Column(String, nullable=True)
    password_salt = Column(String, nullable=True)

    #: Credencial de la caja. La tienen todos.
    pin_hash = Column(String, nullable=False)
    pin_salt = Column(String, nullable=False)

    full_name = Column(String, default="")
    phone = Column(String, default="")
    active = Column(Boolean, default=True, index=True)
    created_at = Column(DateTime, default=utcnow)
    last_login = Column(DateTime, nullable=True)

    @property
    def is_owner(self) -> bool:
        return self.role == ROLE_OWNER

    @property
    def is_admin(self) -> bool:
        return self.role in (ROLE_OWNER, ROLE_ADMIN)

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS.get(self.role, set())

    # ── Credenciales ─────────────────────────────────────────────────────

    def set_pin(self, pin: str) -> None:
        self.pin_hash, self.pin_salt = hash_secret(pin, iterations=PIN_ITERATIONS)

    def check_pin(self, pin: str) -> bool:
        return verify_secret(pin, self.pin_hash, self.pin_salt, PIN_ITERATIONS)

    def set_password(self, password: str) -> None:
        self.password_hash, self.password_salt = hash_secret(
            password, iterations=PASSWORD_ITERATIONS
        )

    def check_password(self, password: str) -> bool:
        if not self.password_hash or not self.password_salt:
            return False
        return verify_secret(
            password, self.password_hash, self.password_salt, PASSWORD_ITERATIONS
        )

    def __repr__(self) -> str:
        return f"<User {self.name} ({self.role})>"
