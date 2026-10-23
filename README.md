# Zyra — Punto de Venta

Punto de venta de escritorio para negocios pequeños en México. Pago único,
funciona sin internet, pensado para la computadora que ya tiene la tienda.

```
┌─ Punto de venta ────────────────────────────────────────────┐
│  4 clientes a la vez  ·  lector de barras  ·  alta rápida   │
│  fiados  ·  análisis del negocio  ·  roles y permisos       │
└─────────────────────────────────────────────────────────────┘
```

> **¿Cómo se usa cada pantalla?** Ver [PANTALLAS.md](PANTALLAS.md): qué hay en
> cada una y cómo funciona, en lenguaje simple.

> **¿Qué falta y qué ya funciona?** Ver [PLAN.md](PLAN.md): inventario de
> funciones, comparación con POS existentes y fases en orden de prioridad.

---

## Qué hace

**Caja**
- Hasta **4 tickets abiertos** a la vez, con marca visual de cuál tiene
  artículos (Alt+1…Alt+4 para cambiar, F12 para cobrar).
- **Lector de barras** que se distingue del tecleo: escaneado va directo al
  carrito, tecleado muestra sugerencias.
- **Teclas de Eleventa**: F1 Ventas, F2 Créditos, F10 Buscar, F12 Cobrar,
  Ctrl+P Producto común, F5/F6 tickets, Ins/+/−/Supr en el carrito.
- **Producto común** (Ctrl+P): alta de lo que llegó sin código, sin salir de la
  venta. Pide costo, precio y unidades para que la utilidad sea real.
- Efectivo, tarjeta, transferencia y fiado, con **montos rápidos** ($190, $200,
  $500) y el cambio en grande.
- **Ventas del día** (F9) y **calculadora de cambio** (Ctrl+K) sin salir del POS.
- **Corte de caja a ciegas**: se cuenta el cajón antes de ver lo esperado.

**Inventario**
- **Códigos internos de 4 dígitos** para lo que no trae código de fábrica
  (un comal, una escoba).
- **Varios códigos por producto** — el caso Hot Wheels: mismo artículo, distinto
  empaque, un solo montón de stock.
- Todo el catálogo en **MAYÚSCULAS** con autocompletado, para que el mismo
  producto no quede capturado de tres formas.
- **Entrada de mercancía** con decisión de precio: mantenerlo, subirlo a todo
  el stock, o **subirlo sólo cuando se acabe lo que ya tenías**.

**Negocio**
- **Análisis del negocio**: no números, conclusiones. *"Los sábados vendes 2.1× más que los
  martes"*, *"Tienes $4 300 parados en mercancía que no se vende"*.
- **Dashboard** con comparaciones justas (hoy contra *ayer a esta hora*) y una
  lista de lo que necesita atención, con botón para resolver cada cosa.
- Fiados con abonos parciales y **créditos a plazos** con calendario.
- **Reportes** por rango en un clic, sin huecos, con período anterior, gastos y
  *lo que te quedó*. Exportación a CSV con costo y utilidad por venta.
- **Gastos** por mes y por categoría.

**Primer arranque**
- **Asistente de bienvenida**: crear el negocio y la cuenta del dueño (correo,
  contraseña y PIN) o traer todo desde un respaldo. Ya no hay `ADMIN`/`1234`.
- **¿Olvidaste tu PIN?** con el correo y la contraseña del dueño.

**Devoluciones**
- Devolver por renglón y por cantidad desde *Ventas del día*, con la mercancía
  de vuelta al inventario (o no, si llegó rota), el efectivo saliendo del cajón
  y la deuda bajando si era fiado.

**Impresión**
- **Hoja de códigos** para escanear desde la caja y **etiquetas** (carta 30,
  A4 65, rollo térmico) en Code 128, a PDF o directo a la impresora.

**Control**
- **Roles**: el cajero vende y cobra fiados; sólo el administrador mueve
  inventario y cambia precios.
- **Bitácora de auditoría**: quién movió el stock y cuándo.
- **Respaldo en un archivo** para cambiar de computadora.

---

## Instalar para desarrollo

```bash
# macOS / Linux
./setup_env_bash.sh

# Windows
.\setup_env_pshell.ps1

conda activate zyra_312_dev
```

Python **3.12**, entorno conda `zyra_312_dev`.

El script instala el proyecto en modo editable (`pip install -e .`). Ese paso
importa: `zyra` vive en `src/`, así que **sin él, ejecutar `app.py` por su ruta
falla con `ModuleNotFoundError: No module named 'zyra'`**. Si te pasa, es que el
entorno se creó antes de que existiera `pyproject.toml`:

```bash
conda activate zyra_312_dev
pip install -e ".[migration,build,dev]"
```

---

## Correr

```bash
zyra                      # normal
zyra --demo --debug       # datos de ejemplo y log completo
zyra --log-sql            # además, cada consulta SQL
zyra --data-dir ./pruebas # base desechable
```

Desde **VSCode**: F5. `.vscode/launch.json` incluye el perfil **Zyra — DEMO: un año de transacciones**, además de normal,
debug, pruebas y migración.

### Datos para desarrollo

Para ver el dashboard con datos, ejecuta **`demo.py`** desde VSCode o selecciona
**Zyra — DEMO: un año de transacciones** y pulsa F5. También puedes usar:

```bash
python demo.py                # acceso al año demo desde el proyecto
zyra --demo-anio              # un año de operación inventada
zyra --demo-anio --dias 90    # sólo tres meses
zyra --demo-anio --semilla 7  # otra "tienda"
```

Genera ventas con horas y temporadas reales, compras al proveedor, mermas,
fiados con abonos, créditos a plazos, devoluciones, gastos fijos y cortes de
caja. Es determinista: la misma semilla da exactamente los mismos datos. Entra
como `ROSA` / `5829` (dueña), `JUANA` / `5678` o `LUIS` / `4682` (cajeros).
El login recuerda estas credenciales y abre **Dashboard → Año** al entrar.

Sin `--data-dir`, el año vive en `.zyra-demo-anio/`, separado del negocio;
`--demo` usa `.zyra-demo/`. Las rutas de base heredadas se ignoran en modo demo.
Puedes vender, cobrar, editar y revisar transacciones sin afectar los datos
reales. Los cambios se conservan entre arranques; no se vuelve a sembrar si ya
hay ventas. Para otra tienda ficticia usa `--data-dir` con una carpeta nueva.
No abras dos procesos sobre la misma carpeta de demo mientras haces cambios.

Sin `--demo`, la primera vez se abre el asistente de bienvenida. Usuarios con
`--demo`:

| Usuario | PIN | Rol |
|---------|-----|-----|
| ADMIN | 1234 | Administrador |
| JUANA | 5678 | Cajero |

### Revisar el layout (modo DEBUG)

Sólo en desarrollo: el binario compilado no lo trae.

- **`Ctrl+Shift+D`** (Cmd+Shift+D en Mac) muestra u oculta los contornos de cada
  elemento, con un color por nivel de anidación. Lo que se corta o se sale sale
  en rojo, y un cuadro arriba a la derecha lista los desbordes. Pasar el ratón
  sobre un elemento muestra su ficha: tamaño real contra ideal y mínimo,
  política de tamaño y márgenes.
- **`zyra --debug-layout`** lo deja encendido al arrancar (o `ZYRA_DEBUG_LAYOUT=1`).
- **`zyra --demo-anio --debug-layout-dump <carpeta>`** guarda un PNG por sección,
  pestaña y ventana emergente, en 1093×614, 1280×720 y 1920×1080, y un
  `reporte.txt` con los desbordes de cada captura. Necesita `--demo-anio`, así
  que nunca toca el negocio.

---

## Respaldos

Todo el negocio vive en un archivo `.zyrabak`. Para cambiar de computadora:
respaldar en la vieja, restaurar en la nueva.

```bash
zyra-backup crear --destino /Volumes/USB/tienda.zyrabak
zyra-backup listar
zyra-backup verificar tienda.zyrabak
zyra-backup restaurar tienda.zyrabak
zyra-backup estado
```

Guía completa: **[docs/RESPALDOS.md](docs/RESPALDOS.md)**

---

## Migrar desde Eleventa

```bash
zyra-migrate inspect "migration db/PDVDATA.FDB"
```

> ⚠️ Requiere **Firebird 2.5** — el que ya trae la PC del cliente dentro de
> Eleventa. Un Firebird más nuevo no puede abrir esos archivos.

Detalle: **[docs/MIGRACION_ELEVENTA.md](docs/MIGRACION_ELEVENTA.md)**

---

## Desarrollo

```bash
pytest                                  # 419 pruebas, sin pantalla
ruff check src/zyra tests build
graphify update .                       # tras modificar código
```

### Compilar

```bash
python build/build_macos.py             # Zyra.app, para probar en Mac
python build\build_windows.py           # sólo desde Windows
```

**No hay cross-compilación de macOS a Windows**: Nuitka compila a C y necesita
el toolchain del sistema anfitrión. El ícono (`assets/icon.ico`) es opcional.

---

## Documentación

| Documento | Para qué |
|-----------|----------|
| [CONTEXT.md](CONTEXT.md) | Estado del proyecto y decisiones del dominio |
| [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | Cómo está organizado el código |
| [docs/RESPALDOS.md](docs/RESPALDOS.md) | Respaldar y cambiar de computadora |
| [docs/SEGURIDAD.md](docs/SEGURIDAD.md) | Roles, PINs, auditoría, contra qué protege |
| [docs/RENDIMIENTO.md](docs/RENDIMIENTO.md) | Mediciones, índices, cómo medir |
| [docs/MIGRACION_ELEVENTA.md](docs/MIGRACION_ELEVENTA.md) | Traer los datos de Eleventa |

Para preguntas sobre el código, el proyecto tiene un grafo de conocimiento:

```bash
graphify query "cómo se registra una venta"
graphify explain "estrategias de precio"
```

---

## Licencia

Ver [LICENSE.txt](LICENSE.txt).


El dashboard reúne ventas, categorías en dona y una lista vertical de atención
con tres niveles: rojo/Urgente, amarillo/Revisar y verde/En orden. Análisis del
negocio muestra una decisión prioritaria, categorías y resultado estimado,
descontando devoluciones en las cifras de ventas/utilidad. Las donas muestran
ventas brutas y ofrecen nombres y porcentajes como alternativa textual.

Los avisos despliegan su explicación al pulsar la cabecera; el botón del
detalle abre la pantalla correspondiente. Sólo la lista tiene scroll vertical.
El refresco conserva expansión, foco y posición. Espacio/Enter despliega;
Tab/Espacio permite activar la acción.
