"""Íconos vectoriales de la app.

## Por qué no emojis

La versión anterior usaba emojis (🛒 📊 💸) como íconos de navegación y botones.
Un emoji lo dibuja la **fuente del sistema**, no la app: en Windows 10 se ve
distinto que en Windows 11, algunos salen en blanco y negro, otros como un
cuadro vacío, y no se les puede cambiar el color para indicar un estado. Para
una app que va a correr en PCs de tienda con Windows de cualquier año, eso es
una lotería.

Aquí se usa **Phosphor** (estilo contorno), empaquetado como fuente vectorial
por `qtawesome`. Escala limpio, toma el color que se le pida, y se ve igual en
todas las máquinas.

## Cómo se usa

Las vistas piden un ícono por **lo que significa**, no por su nombre en la
librería:

```python
icon("cobrar")                # no icon("ph.money")
icon("borrar", color=DANGER)
```

Así, cambiar el ícono de "cobrar" en toda la app es cambiar una línea de
`ICONS`, y ninguna vista conoce `qtawesome`.

`tests/test_icons.py` verifica que **cada** nombre de `ICONS` exista en la
fuente. Un nombre mal escrito falla ahí, no como un botón vacío en la caja.

## Si `qtawesome` no está

La app arranca igual: `icon()` devuelve un ícono vacío y los botones quedan
sólo con texto. Los íconos mejoran la interfaz; no pueden impedir cobrar.
"""

from __future__ import annotations

from functools import lru_cache

from loguru import logger
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon, QPixmap

from zyra.config.theme import ICON_MD, INK

#: Concepto de la app → ícono de Phosphor. Una sola familia, estilo contorno.
ICONS: dict[str, str] = {
    # Navegación
    "venta": "ph.shopping-cart-simple",
    "caja": "ph.money",
    "dashboard": "ph.squares-four",
    "insights": "ph.lightbulb",
    "inventario": "ph.package",
    "creditos": "ph.notebook",
    "reportes": "ph.chart-line-up",
    "gastos": "ph.receipt",
    "configuracion": "ph.gear-six",
    "salir": "ph.sign-out",
    # Acciones
    "buscar": "ph.magnifying-glass",
    "codigo": "ph.barcode",
    "agregar": "ph.plus",
    "quitar": "ph.minus",
    "borrar": "ph.trash",
    "descuento": "ph.percent",
    "cerrar": "ph.x",
    "confirmar": "ph.check",
    "editar": "ph.pencil-simple",
    "cobrar": "ph.money",
    "calculadora": "ph.calculator",
    "exportar": "ph.download-simple",
    "importar": "ph.upload-simple",
    "guardar": "ph.floppy-disk",
    "actualizar": "ph.arrows-clockwise",
    "imprimir": "ph.printer",
    "filtrar": "ph.funnel-simple",
    "ver": "ph.eye",
    "limpiar": "ph.eraser",
    # Cosas
    "producto_comun": "ph.tag",
    "etiqueta": "ph.tag",
    "usuarios": "ph.users-three",
    "usuario": "ph.user-circle",
    "llave": "ph.key",
    "candado": "ph.lock-simple",
    "candado_abierto": "ph.lock-simple-open",
    "tarjeta": "ph.credit-card",
    "efectivo": "ph.money",
    "transferencia": "ph.bank",
    "fiado": "ph.notebook",
    "calendario": "ph.calendar",
    "reloj": "ph.clock",
    "tienda": "ph.storefront",
    "respaldo": "ph.database",
    "carrito_vacio": "ph.shopping-cart-simple",
    "moneda": "ph.coin",
    "billetera": "ph.wallet",
    "ticket": "ph.receipt",
    "estrella": "ph.star",
    "hielo": "ph.snowflake",
    "alerta": "ph.warning",
    "info": "ph.info",
    "ok": "ph.check-circle",
    "error": "ph.x-circle",
    "sube": "ph.trend-up",
    "baja": "ph.trend-down",
    "flecha_derecha": "ph.arrow-right",
    "flecha_izquierda": "ph.arrow-left",
    "flecha_arriba_derecha": "ph.arrow-up-right",
    "entrada": "ph.arrow-down-left",
    "salida": "ph.arrow-up-right",
    "sol": "ph.sun",
    "tarde": "ph.sun-horizon",
    "luna": "ph.moon",
    "teclado": "ph.keyboard",
    "ayuda": "ph.question",
}

_available: bool | None = None


def available() -> bool:
    """¿Se puede dibujar íconos? Falso si `qtawesome` no está instalado."""
    global _available
    if _available is None:
        try:
            import qtawesome  # noqa: F401

            _available = True
        except Exception:  # ImportError, o una fuente dañada
            logger.warning("qtawesome no está disponible: la app irá sin íconos.")
            _available = False
    return _available


@lru_cache(maxsize=512)
def icon(name: str, color: str = INK, active_color: str | None = None) -> QIcon:
    """Ícono por nombre semántico. Vacío si no existe o no hay librería.

    `active_color` es el color cuando el control está seleccionado o con el
    cursor encima (por ejemplo, la sección activa de la barra lateral).
    """
    if not available():
        return QIcon()

    glyph = ICONS.get(name, name)
    try:
        import qtawesome as qta

        options = {"color": color}
        if active_color:
            options["color_active"] = active_color
            options["color_selected"] = active_color
        return qta.icon(glyph, **options)
    except Exception:
        # Un ícono que falta nunca debe tumbar una pantalla.
        logger.warning(f"Ícono no encontrado: {name} ({glyph})")
        return QIcon()


def pixmap(name: str, size: int = ICON_MD, color: str = INK) -> QPixmap:
    """El ícono como imagen, para meterlo en un QLabel."""
    return icon(name, color).pixmap(QSize(size, size))


def resolve(name: str) -> str:
    """El nombre real en la librería para un nombre semántico."""
    return ICONS.get(name, name)
