"""Lógica de negocio. Sin imports de Qt: se puede probar sin pantalla.

En el monolito cada vista abría su propia sesión y escribía SQL a mano dentro de
un callback de botón. Eso hacía imposible testear una venta sin instanciar toda
la UI.

Los permisos se revisan **aquí**, no sólo en la UI: esconder un botón no es un
control de acceso.
"""

from zyra.services import (
    audit_service,
    auth_service,
    backup_service,
    cash_service,
    catalog_service,
    expenses_service,
    insights_service,
    loans_service,
    reports_service,
    sales_service,
    stock_service,
)

__all__ = [
    "auth_service",
    "audit_service",
    "backup_service",
    "cash_service",
    "catalog_service",
    "sales_service",
    "stock_service",
    "loans_service",
    "expenses_service",
    "reports_service",
    "insights_service",
]
