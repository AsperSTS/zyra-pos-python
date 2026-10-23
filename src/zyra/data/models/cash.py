"""Turnos de caja y corte, como en Eleventa.

Reemplaza a la expiración de sesión como control real. Cerrar la sesión a los
15 minutos era tedioso y además no protegía nada: quien quisiera robar sólo
tenía que volver a teclear el PIN.

Lo que **sí** protege es el corte: al abrir se declara el fondo, durante el
turno se registra cada entrada y salida de efectivo, y al cerrar se cuenta lo
que hay. Si falta dinero, se ve el mismo día, con nombre y hora — no tres
semanas después cuando ya nadie se acuerda.

```
  abrir_caja(fondo)  →  ventas y movimientos  →  cerrar_caja(conteo)
       │                                              │
       └── CashSession.opening_amount                 └── diferencia = contado − esperado
```
"""

from __future__ import annotations

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow
from zyra.data.types import Money

STATUS_OPEN = "abierta"
STATUS_CLOSED = "cerrada"

#: Movimientos de efectivo que no son ventas.
CASH_IN = "entrada"  # el dueño mete cambio, un cliente paga un fiado viejo
CASH_OUT = "salida"  # se paga al proveedor, se saca dinero, se compra algo
CASH_DROP = "retiro"  # se saca efectivo a la caja fuerte por seguridad

CASH_MOVE_LABELS = {
    CASH_IN: "Entrada de efectivo",
    CASH_OUT: "Salida de efectivo",
    CASH_DROP: "Retiro a caja fuerte",
}


class CashSession(Base):
    """Un turno de caja, de la apertura al corte."""

    __tablename__ = "cash_sessions"
    __table_args__ = (Index("ix_cash_sessions_status_open", "status", "opened_at"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    status = Column(String, default=STATUS_OPEN, index=True, nullable=False)

    opened_at = Column(DateTime, default=utcnow, index=True, nullable=False)
    opened_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    opened_by_name = Column(String, default="")
    #: Fondo con el que arranca la caja (el cambio del día).
    opening_amount = Column(Money, default=0.0)

    closed_at = Column(DateTime, nullable=True)
    closed_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    closed_by_name = Column(String, default="")
    #: Lo que se contó físicamente al cerrar.
    counted_amount = Column(Money, nullable=True)
    #: Lo que debía haber según el sistema. Se congela al cerrar: si después
    #: se corrige una venta, el corte de aquel día no debe cambiar.
    expected_amount = Column(Money, nullable=True)

    notes = Column(String, default="")
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)

    movements = relationship(
        "CashMovement", back_populates="session", cascade="all, delete-orphan"
    )

    @property
    def is_open(self) -> bool:
        return self.status == STATUS_OPEN

    @property
    def difference(self) -> float:
        """Contado − esperado. Negativo es faltante."""
        if self.counted_amount is None or self.expected_amount is None:
            return 0.0
        return self.counted_amount - self.expected_amount

    def __repr__(self) -> str:
        return f"<CashSession #{self.id} {self.status} {self.opened_at:%d/%m %H:%M}>"


class CashMovement(Base):
    """Entrada o salida de efectivo que no es una venta."""

    __tablename__ = "cash_movements"
    __table_args__ = (Index("ix_cash_movements_session_date", "session_id", "date"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(
        Integer, ForeignKey("cash_sessions.id"), index=True, nullable=False
    )
    date = Column(DateTime, default=utcnow, index=True, nullable=False)

    move_type = Column(String, default=CASH_OUT, nullable=False)
    #: Siempre positivo; el signo lo da `move_type`.
    amount = Column(Money, nullable=False)
    reason = Column(String, default="")

    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_name = Column(String, default="")
    external_id = Column(String, index=True, nullable=True)  # id en el sistema de origen (migración)

    session = relationship("CashSession", back_populates="movements")

    @property
    def signed_amount(self) -> float:
        return self.amount if self.move_type == CASH_IN else -self.amount

    @property
    def move_label(self) -> str:
        return CASH_MOVE_LABELS.get(self.move_type, self.move_type)
