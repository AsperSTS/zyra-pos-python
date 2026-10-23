"""Clientes.

El monolito guardaba el nombre del cliente como texto libre dentro de cada
fiado. Eleventa sí tiene un catálogo de clientes, así que se modela aparte
para que la migración no pierda teléfonos ni saldos históricos.
"""

from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.orm import relationship

from zyra.data.base import Base, utcnow
from zyra.data.types import Money


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, index=True)
    phone = Column(String, default="")
    email = Column(String, default="")
    notes = Column(String, default="")
    credit_limit = Column(Money, default=0.0)
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)
    external_id = Column(String, index=True, nullable=True)

    loans = relationship("Loan", back_populates="customer")

    def __repr__(self) -> str:
        return f"<Customer {self.name}>"
