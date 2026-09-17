"""Atajos de teclado, en un solo lugar.

**Un cajero que viene de Eleventa tiene las teclas en los dedos.** Si F12 no
cobra, la app se siente rota aunque funcione perfecto. Por eso el mapa vive
aquí y no repartido por las vistas: cambiar una tecla es cambiar una línea.

> ⚠️ **Verificar contra la instalación real de Eleventa antes de cerrar esto.**
> El mapa de abajo sigue la convención habitual de un POS mexicano, pero no
> está confirmado tecla por tecla contra Eleventa. Ajustar es tocar sólo este
> archivo; nada más conoce las teclas.

Los atajos son globales a la ventana: funcionan sin importar dónde esté el
foco, porque en una caja el cursor casi siempre está en el campo de escaneo.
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
    #: Si es False, no se muestra en la barra de ayuda (pero funciona).
    visible: bool = True


# ── Acciones ─────────────────────────────────────────────────────────────
# Nombres estables: las vistas se registran contra estos, no contra teclas.
ACTION_HELP = "ayuda"
ACTION_SEARCH_PRODUCT = "buscar_producto"
ACTION_SALES_TODAY = "ventas_del_dia"
ACTION_COMMON_PRODUCT = "producto_comun"
ACTION_CALCULATOR = "calculadora"
ACTION_CREDITS = "creditos"
ACTION_CASH_OUT = "retiro_efectivo"
ACTION_CASH_IN = "ingreso_efectivo"
ACTION_PURCHASES = "compras"
ACTION_CASH_CUT = "corte_caja"
ACTION_CANCEL_SALE = "cancelar_venta"
ACTION_CHECKOUT = "cobrar"

#: El mapa. Orden = orden en la barra de ayuda.
SHORTCUTS: tuple[Shortcut, ...] = (
    Shortcut("F1", ACTION_HELP, "Ayuda", "Ver todos los atajos"),
    Shortcut(
        "F2", ACTION_SEARCH_PRODUCT, "Buscar", "Buscar un producto por nombre"
    ),
    Shortcut("F3", ACTION_SALES_TODAY, "Ventas", "Ventas de hoy", permission="ver_reportes"),
    Shortcut(
        "F4",
        ACTION_COMMON_PRODUCT,
        "Producto común",
        "Dar de alta algo sin código de barras",
        permission="alta_rapida_producto",
    ),
    Shortcut("F5", ACTION_CALCULATOR, "Calculadora", "Calcular el cambio"),
    Shortcut(
        "F6", ACTION_CREDITS, "Créditos", "Fiados y pagos a plazos",
        permission="cobrar_fiado",
    ),
    Shortcut(
        "F7", ACTION_CASH_OUT, "Retiro", "Sacar efectivo de la caja",
        permission="movimiento_caja",
    ),
    Shortcut(
        "F8", ACTION_CASH_IN, "Ingreso", "Meter efectivo a la caja",
        permission="movimiento_caja",
    ),
    Shortcut(
        "F9", ACTION_PURCHASES, "Compras", "Registrar mercancía que llegó",
        permission="entrada_stock",
    ),
    Shortcut(
        "F10", ACTION_CASH_CUT, "Corte", "Cerrar la caja y contar",
        permission="cerrar_caja",
    ),
    Shortcut(
        "F11", ACTION_CANCEL_SALE, "Cancelar", "Vaciar el ticket actual"
    ),
    Shortcut("F12", ACTION_CHECKOUT, "Cobrar", "Cobrar el ticket"),
)

#: Atajos que no son teclas de función. No salen en la barra de ayuda.
#:
#: Los tickets van con **Alt**, no con Ctrl: Ctrl+1…9 ya cambia de sección en
#: toda la app, y con la misma tecla registrada dos veces Qt no ejecuta
#: ninguna de las dos (en el POS, Ctrl+2 no hacía nada).
EXTRA_SHORTCUTS: tuple[Shortcut, ...] = (
    Shortcut("Alt+1", "ticket_1", "Cliente 1", "Cambiar al ticket 1", visible=False),
    Shortcut("Alt+2", "ticket_2", "Cliente 2", "Cambiar al ticket 2", visible=False),
    Shortcut("Alt+3", "ticket_3", "Cliente 3", "Cambiar al ticket 3", visible=False),
    Shortcut("Alt+4", "ticket_4", "Cliente 4", "Cambiar al ticket 4", visible=False),
    Shortcut("Esc", "limpiar_busqueda", "Limpiar", "Limpiar el campo de búsqueda", visible=False),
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


def allowed_shortcuts(can) -> tuple[Shortcut, ...]:
    """Los que el rol actual puede usar.

    `can` es una función que recibe un permiso y devuelve bool — normalmente
    `auth_service.can`. Se pasa como argumento para no importar servicios
    desde `config/`, que está por debajo en las capas.
    """
    return tuple(
        s
        for s in visible_shortcuts()
        if s.permission is None or can(s.permission)
    )
