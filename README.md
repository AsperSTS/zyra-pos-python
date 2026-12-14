# Zyra — Punto de Venta

Punto de venta de escritorio para negocios pequeños en México. Funciona sin internet, en la computadora que ya tiene la tienda.

## Qué hace

- **Caja:** hasta 4 tickets abiertos, lector de barras, efectivo, tarjeta, transferencia y fiado.
- **Atajos tipo Eleventa:** F1 ventas, F10 buscar, F12 cobrar.
- **Corte de caja a ciegas** y ventas del día.
- **Inventario:** códigos internos, varios códigos por producto, producto común.
- **Créditos a plazos** y análisis del negocio con gráficas.
- **Roles y permisos** por usuario.
- **Migración desde Eleventa**, con dinero guardado en centavos.

## Instalación

Requiere Python 3.12.

```bash
pip install -r requirements.txt
PYTHONPATH=src python -m zyra.app
```

Las guías de uso están en [PANTALLAS.md](PANTALLAS.md) y el plan de trabajo en [PLAN.md](PLAN.md).

## Tecnología

PySide6, SQLAlchemy y SQLite. Hay una versión posterior en Rust; este repositorio queda como referencia.

## Licencia

[PolyForm Noncommercial 1.0.0](LICENSE). Uso no comercial permitido; para vender o redistribuir, pide autorización al autor.
