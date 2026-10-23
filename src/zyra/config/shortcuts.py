"""Atajos de teclado, en un solo lugar.

**Un cajero que viene de Eleventa tiene las teclas en los dedos.** Si F12 no
cobra, la app se siente rota aunque funcione perfecto. Por eso el mapa vive
aquí y no repartido por las vistas: cambiar una tecla es cambiar una línea.

## De dónde sale cada tecla

Verificado contra la documentación oficial de Eleventa (eleventa.com/aprender,
septiembre de 2026):

| Tecla | En Eleventa | Aquí |
|---|---|---|
| F1 | Ventas | Punto de Venta |
| F2 | Clientes con crédito | Créditos |
| F3 | Catálogo de productos | Inventario |
| F4 | Control de inventario | Inventario |
| F5 | Cambiar de ticket pendiente | Siguiente ticket |
| F6 | Dejar ticket pendiente | Atender a otro cliente (primer ticket libre) |
| F10 | Buscar productos | Ir al buscador |
| F12 | Cobrar | Cobrar |
| Ctrl+P | Artículo común | Producto común |
| Ins | Varios (cantidad) | Cambiar cantidad del renglón |
| + / − | Subir / bajar cantidad | Igual |
| Supr | Borrar artículo | Igual |

**No documentado en Eleventa** (se eligió aquí; ajustar si una instalación
real dice otra cosa): F7 Entradas y F8 Salidas de efectivo, F9 Ventas del día,
F11 Corte, Ctrl+K Calculadora, Ctrl+H Ayuda, Ctrl+Supr Vaciar ticket.

Los atajos del POS son de la ventana: funcionan sin importar dónde esté el
foco, porque en una caja el cursor casi siempre está en el campo de escaneo.
Las de sección (F1–F4) funcionan en toda la app.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Shortcut:
    """Una tecla y lo que hace."""

    key: str
    action: str
    label: str
    #: Qué hace, en la barra de ayuda de abajo del POS.
    hint: str = ""
    #: Permiso necesario. None = cualquiera con sesión.
    permission: str | None = None
    #: Si es False, no se muestra en la barra de atajos (pero funciona).
    visible: bool = True


# ── Acciones ─────────────────────────────────────────────────────────────
# Nombres estables: las vistas se registran contra estos, no contra teclas.
ACTION_HELP = "ayuda"
ACTION_SEARCH_PRODUCT = "buscar_producto"
ACTION_SALES_TODAY = "ventas_del_dia"
ACTION_COMMON_PRODUCT = "producto_comun"
ACTION_CALCULATOR = "calculadora"
ACTION_CASH_OUT = "retiro_efectivo"
ACTION_CASH_IN = "ingreso_efectivo"
ACTION_CASH_CUT = "corte_caja"
ACTION_CANCEL_SALE = "cancelar_venta"
ACTION_CHECKOUT = "cobrar"
ACTION_QUANTITY = "cantidad"
ACTION_NEXT_TICKET = "siguiente_ticket"
ACTION_FREE_TICKET = "otro_cliente"
ACTION_CLEAR_SEARCH = "limpiar_busqueda"

#: El mapa del POS. Orden = orden en la barra de atajos.
SHORTCUTS: tuple[Shortcut, ...] = (
    Shortcut("F10", ACTION_SEARCH_PRODUCT, "Buscar", "Buscar un producto por nombre"),
    Shortcut(
        "Ctrl+P", ACTION_COMMON_PRODUCT, "Producto común", "Dar de alta algo sin código de barras",
        permission="alta_rapida_producto",
    ),
    Shortcut("Ins", ACTION_QUANTITY, "Cantidad", "Cambiar la cantidad del renglón"),
    Shortcut("F5", ACTION_NEXT_TICKET, "Cambiar", "Pasar al siguiente ticket"),
    Shortcut("F6", ACTION_FREE_TICKET, "Otro cliente", "Dejar este ticket y abrir uno libre"),
    Shortcut("F7", ACTION_CASH_IN, "Entrada", "Meter efectivo a la caja", permission="movimiento_caja"),
    Shortcut("F8", ACTION_CASH_OUT, "Salida", "Sacar efectivo de la caja", permission="movimiento_caja"),
    Shortcut("F9", ACTION_SALES_TODAY, "Ventas hoy", "Lo que se ha vendido hoy", permission="ver_reportes"),
    Shortcut("F11", ACTION_CASH_CUT, "Corte", "Cerrar la caja y contar", permission="cerrar_caja"),
    Shortcut("Ctrl+K", ACTION_CALCULATOR, "Calculadora", "Calcular el cambio", visible=False),
    Shortcut("Ctrl+H", ACTION_HELP, "Ayuda", "Ver todos los atajos"),
    Shortcut("F12", ACTION_CHECKOUT, "Cobrar", "Cobrar el ticket"),
)

#: Atajos del POS que no salen en la barra.
EXTRA_SHORTCUTS: tuple[Shortcut, ...] = (
    Shortcut("Ctrl+Del", ACTION_CANCEL_SALE, "Vaciar ticket", "Quitar todo del ticket", visible=False),
    Shortcut("Alt+1", "ticket_1", "Cliente 1", "Cambiar al ticket 1", visible=False),
    Shortcut("Alt+2", "ticket_2", "Cliente 2", "Cambiar al ticket 2", visible=False),
    Shortcut("Alt+3", "ticket_3", "Cliente 3", "Cambiar al ticket 3", visible=False),
    Shortcut("Alt+4", "ticket_4", "Cliente 4", "Cambiar al ticket 4", visible=False),
    Shortcut("Esc", ACTION_CLEAR_SEARCH, "Limpiar", "Limpiar el campo de búsqueda", visible=False),
)

#: Teclas que actúan sobre el carrito **cuando el buscador está vacío**. No se
#: registran como `QShortcut`: el campo de texto se las comería (Supr borra
#: letras, + se escribe). Las atiende el filtro de eventos del ticket.
CART_KEYS: tuple[tuple[str, str], ...] = (
    ("+", "Subir la cantidad del renglón"),
    ("−", "Bajar la cantidad del renglón"),
    ("Supr", "Quitar el renglón"),
)

#: Teclas de sección, como la barra de Eleventa. Funcionan en toda la app,
#: junto con Ctrl+1…9. El texto es la etiqueta de la sección en el sidebar.
NAV_SHORTCUTS: tuple[tuple[str, str], ...] = (
    ("F1", "Punto de Venta"),
    ("F2", "Créditos"),
    ("F3", "Inventario"),
    ("F4", "Inventario"),
)

BY_ACTION: dict[str, Shortcut] = {s.action: s for s in SHORTCUTS + EXTRA_SHORTCUTS}


def key_for(action: str) -> str:
    """La tecla de una acción, o "" si no tiene.

    Para etiquetar botones: `f"COBRAR ({key_for(ACTION_CHECKOUT)})"`.
    """
    shortcut = BY_ACTION.get(action)
    return shortcut.key if shortcut else ""


def visible_shortcuts() -> tuple[Shortcut, ...]:
    """Los que salen en la barra de ayuda del POS."""
    return tuple(s for s in SHORTCUTS if s.visible)


def allowed_shortcuts(can, include_hidden: bool = False) -> tuple[Shortcut, ...]:
    """Los que el rol actual puede usar.

    `can` es una función que recibe un permiso y devuelve bool — normalmente
    `auth_service.can`. Se pasa como argumento para no importar servicios
    desde `config/`, que está por debajo en las capas.
    """
    pool = SHORTCUTS + EXTRA_SHORTCUTS if include_hidden else visible_shortcuts()
    return tuple(s for s in pool if s.permission is None or can(s.permission))
