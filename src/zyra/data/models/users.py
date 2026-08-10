"""Usuarios y roles.

El caso que esto resuelve: el dueño captura la mercancía que entra; un empleado
no debe poder hacerlo. Si el empleado puede ajustar el stock, puede irse
llevando mercancía poco a poco y "cuadrar" el inventario a mano — y no queda
rastro.

Por eso las operaciones sensibles (entradas de stock, cambios de precio,
borrar ventas) exigen rol de administrador, y **todo movimiento de inventario
queda firmado con el usuario que lo hizo**.
"""

from __future__ import annotations

import hashlib
import secrets

from sqlalchemy import Boolean, Column, DateTime, Integer, String

from zyra.data.base import Base, utcnow

ROLE_ADMIN = "admin"
ROLE_CASHIER = "cajero"

ROLE_LABELS = {
    ROLE_ADMIN: "Administrador",
    ROLE_CASHIER: "Cajero",
}

#: Qué puede hacer cada rol. El cajero puede vender y cobrar fiados; todo lo
#: que toca dinero o inventario "hacia arriba" es del administrador.
PERMISSIONS: dict[str, set[str]] = {
    ROLE_ADMIN: {
        "vender",
        "cobrar_fiado",
        "crear_fiado",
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
    },
    ROLE_CASHIER: {
        "vender",
        "cobrar_fiado",
        "crear_fiado",
        # Puede dar de alta un producto que llegó sin código en plena venta:
        # negárselo lo obligaría a no cobrarlo o a cobrarlo "por fuera".
        "alta_rapida_producto",
    },
}


def hash_pin(pin: str, salt: str | None = None) -> tuple[str, str]:
    """PBKDF2 sobre el PIN. Devuelve (hash, salt).

    Un PIN de 4 dígitos tiene 10 000 combinaciones: es débil por definición y
    no pretende resistir un ataque offline. Lo que evita es que un empleado
    lea el PIN del dueño abriendo el archivo de la base con un visor de SQLite.
    """
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return digest.hex(), salt


def verify_pin(pin: str, stored_hash: str, salt: str) -> bool:
    candidate, _ = hash_pin(pin, salt)
    return secrets.compare_digest(candidate, stored_hash)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)
    role = Column(String, default=ROLE_CASHIER, nullable=False)
    pin_hash = Column(String, nullable=False)
    pin_salt = Column(String, nullable=False)
    active = Column(Boolean, default=True, index=True)
    created_at = Column(DateTime, default=utcnow)
    last_login = Column(DateTime, nullable=True)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)

    def can(self, permission: str) -> bool:
        return permission in PERMISSIONS.get(self.role, set())

    def set_pin(self, pin: str) -> None:
        self.pin_hash, self.pin_salt = hash_pin(pin)

    def check_pin(self, pin: str) -> bool:
        return verify_pin(pin, self.pin_hash, self.pin_salt)

    def __repr__(self) -> str:
        return f"<User {self.name} ({self.role})>"
