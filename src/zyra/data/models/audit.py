"""Bitácora de auditoría.

Qué pasó, quién lo hizo y cuándo — para las operaciones que mueven dinero o
inventario. Existe por una razón concreta: cuando el inventario no cuadra o
falta efectivo, la pregunta siempre es "¿quién y cuándo?", y sin bitácora la
respuesta es una discusión.

**Es de sólo escritura desde la app**: no hay forma de editar ni borrar
entradas desde la interfaz, ni siquiera como administrador. Un registro que el
sospechoso puede borrar no sirve de nada.
"""

from __future__ import annotations

from sqlalchemy import Column, DateTime, Index, Integer, String

from zyra.data.base import Base, utcnow

# Acciones registradas. Sólo lo que importa para una investigación:
# no se audita "abrió la pantalla de reportes".
AUDIT_LOGIN = "sesion.entrar"
AUDIT_LOGIN_FAILED = "sesion.fallida"
AUDIT_LOGOUT = "sesion.salir"
AUDIT_LOCKOUT = "sesion.bloqueada"

AUDIT_SALE = "venta.cobrar"
AUDIT_SALE_VOID = "venta.cancelar"
AUDIT_REFUND = "venta.devolucion"

AUDIT_STOCK_ENTRY = "inventario.entrada"
AUDIT_STOCK_ADJUST = "inventario.ajuste"
AUDIT_PRICE_CHANGE = "precio.cambio"

AUDIT_USER_CREATE = "usuario.crear"
AUDIT_USER_PIN = "usuario.pin"
AUDIT_USER_DISABLE = "usuario.desactivar"

AUDIT_CASH_OPEN = "caja.abrir"
AUDIT_CASH_CLOSE = "caja.cerrar"
AUDIT_CASH_MOVE = "caja.movimiento"

AUDIT_EXPENSE_ADD = "gasto.registrar"
AUDIT_EXPENSE_DELETE = "gasto.borrar"

AUDIT_BACKUP = "respaldo.crear"
AUDIT_RESTORE = "respaldo.restaurar"
AUDIT_REPORT_EXPORT = "reporte.pdf.exportar"

AUDIT_LABELS = {
    AUDIT_LOGIN: "Inició sesión",
    AUDIT_LOGIN_FAILED: "Intento fallido de acceso",
    AUDIT_LOGOUT: "Cerró sesión",
    AUDIT_LOCKOUT: "Usuario bloqueado por intentos fallidos",
    AUDIT_SALE: "Cobró una venta",
    AUDIT_SALE_VOID: "Canceló una venta",
    AUDIT_REFUND: "Registró una devolución",
    AUDIT_STOCK_ENTRY: "Registró entrada de mercancía",
    AUDIT_STOCK_ADJUST: "Ajustó el inventario",
    AUDIT_PRICE_CHANGE: "Cambió un precio",
    AUDIT_USER_CREATE: "Creó un usuario",
    AUDIT_USER_PIN: "Cambió un PIN",
    AUDIT_USER_DISABLE: "Desactivó un usuario",
    AUDIT_CASH_OPEN: "Abrió la caja",
    AUDIT_CASH_CLOSE: "Hizo el corte de caja",
    AUDIT_CASH_MOVE: "Movió efectivo de la caja",
    AUDIT_EXPENSE_ADD: "Registró un gasto",
    AUDIT_EXPENSE_DELETE: "Borró un gasto",
    AUDIT_BACKUP: "Creó un respaldo",
    AUDIT_RESTORE: "Restauró un respaldo",
    AUDIT_REPORT_EXPORT: "Exportó un reporte PDF",
}

#: Acciones que merecen revisarse aunque no haya sospecha.
AUDIT_SENSITIVE = frozenset(
    {
        AUDIT_REPORT_EXPORT,
        AUDIT_STOCK_ADJUST,
        AUDIT_SALE_VOID,
        AUDIT_REFUND,
        AUDIT_PRICE_CHANGE,
        AUDIT_USER_PIN,
        AUDIT_LOCKOUT,
        AUDIT_CASH_MOVE,
        AUDIT_EXPENSE_DELETE,
        AUDIT_CASH_CLOSE,
        AUDIT_RESTORE,
    }
)


class AuditEntry(Base):
    __tablename__ = "audit_log"
    # Se consulta por fecha ("qué pasó ayer") y por usuario ("qué hizo Juana").
    __table_args__ = (
        Index("ix_audit_date_action", "date", "action"),
        Index("ix_audit_user_date", "user_id", "date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(DateTime, default=utcnow, index=True, nullable=False)

    action = Column(String, nullable=False, index=True)
    #: Se guarda el **nombre**, no sólo el id: si el usuario se borra o se
    #: renombra, la bitácora debe seguir diciendo quién fue en ese momento.
    user_id = Column(Integer, nullable=True)
    user_name = Column(String, default="")

    #: Sobre qué recayó la acción ("producto", "venta"...) y su id.
    target_type = Column(String, default="")
    target_id = Column(Integer, nullable=True)
    #: Descripción en español, ya redactada. La bitácora se lee, no se procesa.
    detail = Column(String, default="")

    @property
    def action_label(self) -> str:
        return AUDIT_LABELS.get(self.action, self.action)

    @property
    def is_sensitive(self) -> bool:
        return self.action in AUDIT_SENSITIVE

    def __repr__(self) -> str:
        return f"<AuditEntry {self.date:%Y-%m-%d %H:%M} {self.action} {self.user_name}>"
