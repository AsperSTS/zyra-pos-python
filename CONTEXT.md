# CONTEXT.md — Zyra Punto de Venta

Contexto técnico del proyecto. Para navegar el código usa el grafo:
`graphify query "<pregunta>"` (ver [CLAUDE.md](CLAUDE.md)).

---

## Qué es

POS de escritorio para negocios pequeños en México — tienditas, regalos,
papelerías. Pago único, licencia de por vida. Compite con Eleventa, y poder
**migrar los datos de Eleventa** es parte central del producto.

- **Destino:** Windows 10/11 x64.
- **Desarrollo:** macOS (Apple Silicon), desde VSCode.
- **Python:** 3.12, entorno conda `zyra_312_dev`.

---

## Estado

| Área | Estado |
|------|--------|
| Modularización | ✅ `src/main.py` (2 449 líneas) → 60+ módulos en `src/zyra/` |
| Sistema de diseño y UI responsive | ✅ v2: carbón + lima, contraste verificado por pruebas, íconos Phosphor |
| Roles y permisos | ✅ Dueño / administrador / cajero, con bloqueo en los servicios |
| 4 carritos simultáneos | ✅ |
| Alta rápida en caja | ✅ Con autocompletado y código interno automático |
| Multicódigo (caso Hot Wheels) | ✅ |
| Precio a stock nuevo vs. todo | ✅ Con activación automática |
| Lector de barras | ✅ Detecta escaneo vs. tecleo; Enter, Enter numérico y Tab |
| Análisis del negocio | ✅ 8 generadores, recomendación prioritaria, categorías en dona y comparación temporal |
| Migración Eleventa | ✅ Herramienta lista; ⚠️ falta el `extract` real |
| Compilación Mac y Windows | ✅ Mac compilado (`dist/Zyra.app`, 280 MB, 14 min) y arranca sin errores; ⚠️ Windows sin compilar |
| Respaldo/restauración portable | ✅ `.zyrabak` con checksum y CLI |
| Auditoría, bloqueo y expiración | ✅ |
| Rendimiento | ✅ Catálogo 5× más rápido, N+1 eliminados |
| Migración automática de esquema | ✅ Con respaldo previo, probada sobre una base real |
| Pruebas | ✅ 721 (incluye pantallas a 543 px de alto, base vacía, datos extremos y fuente ancha tipo Windows) (sesiones, UI en cuatro resoluciones, avisos desplegables, fallos transaccionales, concurrencia y caja/créditos) |
| Guía de pantallas para usuarios | ✅ [PANTALLAS.md](PANTALLAS.md) |
| Impresión de códigos (hoja y etiquetas) | ✅ Code 128 propio, verificado con lector real |
| Asistente de primer arranque y recuperar PIN | ✅ |
| Teclas como Eleventa | ✅ Las documentadas por Eleventa; el resto marcado en `config/shortcuts.py` |
| Devoluciones (reembolsos) | ✅ Stock y efectivo en una transacción; fiado reduce deuda pendiente. ❌ Reembolso de abonos previos |
| Datos demo de un año | ✅ `--demo-anio`, determinista |
| Pantallas sin scroll (pestañas) | ✅ Dashboard, Reportes, Caja y Análisis |
| Impresión de tickets | ❌ No implementada |

---

## Integridad de operaciones

Ventas, devoluciones, créditos, abonos, entradas de stock y cortes reservan la
escritura antes de leer saldos (`BEGIN IMMEDIATE` en SQLite). Se usa WAL con
`synchronous=FULL`. Los fallos revierten la operación completa; se rechazan
importes y cantidades no finitos.

Enganches, abonos y liquidaciones ingresan efectivo automáticamente. Devoluciones
en efectivo lo retiran. Documento, stock/deuda y movimiento se confirman juntos;
necesitan caja abierta. No registrar esos importes otra vez como entrada manual.

## Arquitectura

Cuatro capas, dependencias en una sola dirección:

```
  ui/          PySide6. Widgets, diálogos, vistas. Sin SQL.
   │
   ▼
  services/    Reglas de negocio y permisos. Sin Qt — se prueba sin pantalla.
   │
   ▼
  data/        Modelos SQLAlchemy, sesiones, sembrado.
   │
   ▼
  config/      Rutas por SO, ajustes, tokens de diseño.  ← core/ (texto, formato, logging)
```

**La regla que lo sostiene: `services/` no importa Qt y `ui/` no escribe SQL.**
Romperla es lo que convirtió al archivo original en un monolito.

### Por qué PySide6 y no otra cosa

Se evaluó cambiar de librería. Se mantiene PySide6:

| Alternativa | Por qué no |
|-------------|------------|
| Electron / Tauri + React | 150 MB+, necesita Node en el build, y la PC de una tiendita suele ser vieja |
| Flet (Flutter) | Widgets de tabla flojos; una tabla de inventario de 3 000 filas es el corazón de la app |
| Kivy | No se ve nativo; en Windows desentona |
| CustomTkinter | Tablas y diálogos muy limitados |

PySide6 da rendimiento nativo, funciona sin internet, lee el escáner como
teclado, imprime directo y Nuitka lo compila a un ejecutable. **La UI vieja no
se veía anticuada por Qt** sino porque cada widget traía su propio QSS con
literales hex. Eso es lo que se cambió.

### Sistema de diseño

- `config/theme.py` — tokens: rampa de color única, escala de espaciado de 4 px,
  escala tipográfica por rol, radios, breakpoints.
- `ui/stylesheet.py` — un QSS global aplicado a la QApplication. Los widgets se
  estilizan por clase (`ZyraCard`) o propiedad dinámica (`variant`, `tone`),
  nunca con hoja propia.
- `ui/responsive.py` — `ResponsiveMixin` (avisa al cambiar de breakpoint, no en
  cada píxel), `FlowLayout` y `FlowRow` (salto de línea con altura correcta),
  `ResponsiveGrid` (cuenta también el espacio entre tarjetas).

La revisión de layouts usa un año demo y nombres largos en 940×620, 1280×720,
1366×768 y 1920×1080. Detecta recortes de texto, encabezados, controles y scroll
horizontal en tablas. También verifica etiquetas de gráficas tras redimensionar.

Dashboard despliega sus alertas en una lista con scroll vertical interno;
conserva foco, expansión y posición al refrescar. Reportes tiene una pestaña Resumen para las
seis cifras. Producto, entrada de stock, crédito y corte usan pestañas para
mantener sus botones dentro de la ventana. Los historiales de créditos separan
calendario y abonos. `ElidedLabel` conserva el texto completo en su tooltip.

Breakpoints: `compacto` <1100 (sidebar colapsado a íconos), `mediano` 1100+,
`amplio` 1400+, `extra` 1800+.

**Versión 2 (inspirada en dashboards modernos):** fondo gris claro, superficies
blancas, **una** tarjeta carbón por pantalla para la cifra principal y **lima**
sólo como relleno de la acción principal (nunca como color de texto: no llega
a 4.5:1 sobre blanco). `tests/test_theme.py` mide el contraste de cada par
texto/fondo y truena si alguien baja un gris.

- **Íconos:** `ui/icons.py` traduce nombres del negocio (`"cobrar"`, `"fiado"`)
  a Phosphor vía `qtawesome`. Nada de emojis: dependen de la fuente de Windows
  y salen en blanco y negro o como cuadros. `tests/test_ui_sin_emojis.py` lo
  vigila y `tests/test_icons.py` verifica que cada nombre exista.
- **Celdas con botones o insignias:** siempre con `helpers.centered()` y filas
  de 48 px (`set_touch_mode`). El `padding` de las celdas en el QSS encoge los
  widgets de celda: una columna con un botón de 32 px necesita ~64.
- **Hojas locales con selector** (`QWidget#Nombre { … }`): una hoja sin selector
  se hereda a todos los hijos y le gana a la global.

### Mapa de archivos

```
src/zyra/
├── app.py                    Arranque: argparse, login, QApplication
├── config/
│   ├── paths.py              %APPDATA%\Zyra · ~/Library/Application Support/Zyra
│   ├── settings.py           settings.json del negocio
│   └── theme.py              Tokens de diseño y breakpoints
├── core/
│   ├── text.py               MAYÚSCULAS, búsqueda sin acentos, códigos
│   ├── formatting.py         fmt_money, rangos de fecha
│   └── logging.py            loguru + captura de excepciones de Qt
├── data/
│   ├── database.py           get_db(), session_scope(), respaldo en línea
│   ├── storage.py            Dónde viven los respaldos (nube futura)
│   ├── seed.py               Datos demo (opt-in)
│   └── models/               catalog · customers · sales · loans · expenses
│                             · stock · users · audit
├── cli/
│   └── backup_cli.py         zyra-backup
├── services/
│   ├── auth_service.py       Sesión, roles, permisos, bloqueo, expiración
│   ├── audit_service.py      Bitácora de quién hizo qué
│   ├── backup_service.py     Respaldo .zyrabak y mantenimiento
│   ├── catalog_service.py    Productos, códigos, alta rápida
│   ├── stock_service.py      Entradas y estrategias de precio
│   ├── sales_service.py      Cart, checkout
│   ├── loans_service.py      Fiados y abonos
│   ├── expenses_service.py   Gastos
│   ├── dashboard_service.py  Datos del dashboard, alertas, comparaciones justas
│   ├── reports_service.py    Reportes por rango (sin pandas) y CSV
│   ├── setup_service.py      Primer arranque y recuperación de PIN
│   ├── returns_service.py    Devoluciones: stock, efectivo y fiados
│   ├── labels_service.py     Etiquetas y hoja de códigos (medidas en mm)
│   └── (data/demo_year.py)   Un año de operación inventada, determinista
│   └── insights_service.py   Observaciones accionables
├── ui/
│   ├── stylesheet.py         QSS global
│   ├── responsive.py         Breakpoints, FlowLayout, ResponsiveGrid
│   ├── main_window.py        Sidebar + stack + permisos
│   ├── icons.py              Nombres del negocio → íconos Phosphor
│   ├── printing.py           Dibujo de etiquetas/hoja a PDF o impresora
│   ├── widgets/              buttons · cards · charts · inputs · tables
│   │                         · shortcut_bar
│   ├── dialogs/              login · payment · product · quick_product
│   │                         · stock_entry · abono · cash · credit
│   │                         · barcodes · users · quick_tools
│   │                         · onboarding · recover_pin · print_codes
│   └── views/                pos · cash · dashboard · insights · inventory
│                             · loans · reports · expenses · settings
└── migration/
    ├── cli.py                zyra-migrate
    └── eleventa/             source · mapping · importer
```

---

## Decisiones del dominio

Cada una responde a un problema real de una tiendita mexicana.

### Todo en MAYÚSCULAS

El mismo producto se captura como "coca cola", "Coca Cola" y "COCA COLA" en la
misma semana, y los reportes muestran tres productos distintos. `core/text.py`
normaliza en un solo punto. Los **acentos se conservan** al guardar ("AZÚCAR")
porque en un ticket se ve mal sin ellos; `search_key()` los quita sólo para
comparar, así que escribir "azucar" encuentra "AZÚCAR".

### Productos sin código de barras — dos caminos

Un comal o una escoba no traen código. Se implementaron **las dos** opciones:

1. **Código interno de 4 dígitos** (`Product.internal_code`), asignado
   automáticamente. Se teclea en la caja. Los códigos se toman **al azar**, no
   secuencialmente: con 1000, 1001, 1002…, un dedazo daría con otro producto
   real; salteados, casi siempre no encuentra nada.
2. **Alta rápida desde la caja** (`QuickProductDialog`, Ctrl+P): nombre,
   precio y categoría, con autocompletado sobre lo que ya existe. El cajero
   puede hacerlo sin ser administrador — negárselo lo obligaría a cobrar por
   fuera.

**Impresión** (`services/labels_service.py`, `ui/printing.py`,
`core/code128.py`): hoja de códigos para la caja y etiquetas en tres formatos.
El Code 128 es propio (sin dependencias) y se verificó dibujándolo, pasándolo a
PDF, rasterizándolo y leyéndolo con zxing: todos los códigos se leen, incluidos
los EAN de 13 dígitos en la etiqueta chica.

### Multicódigo: el caso Hot Wheels

Son el mismo artículo para el negocio (mismo precio, mismo estante, mismo
montón de stock) pero cada empaque trae un código distinto. `ProductBarcode`
permite N códigos → 1 producto. Sin esto el reporte diría "40 productos
distintos de 1 pieza" en vez de "40 Hot Wheels".

### Precio: stock viejo vs. stock nuevo

Llega mercancía más cara. Tres respuestas, en `stock_service`:

- `PRICE_KEEP` — no tocar el precio (el costo sí se actualiza, si no el margen
  reportado sería mentira).
- `PRICE_ALL` — sube ya, también para lo viejo.
- `PRICE_NEW_ONLY` — **se respeta el precio viejo hasta agotar lo que había.**

La tercera es la que la gente pide y ningún POS chico implementa. Se hace con un
umbral, no con lotes FIFO: se guarda `next_sale_price` y el nivel de stock al
que entra en vigor. Cuando las ventas bajan a ese número, el precio cambia solo
(`apply_pending_price_changes()`, llamado tras cada venta). Es aproximado —no
rastrea qué pieza física es de qué compra— pero exacto en lo que importa: no
cobrarle de más al cliente por la mercancía vieja. El cambio de precio y la
venta se confirman en la misma transacción: si cualquiera falla, se revierten
venta, stock y precio.

### Roles

El caso: el dueño captura la mercancía; un empleado no debe poder. Si pudiera
ajustar el stock, podría llevarse mercancía y "cuadrar" el inventario a mano.

- `entrada_stock` y `cambiar_precio` son sólo de administrador.
- **Todo movimiento queda firmado** con el usuario que lo hizo (`StockEntry.user_id`).
- Los permisos se revisan **en los servicios**, no sólo en la UI: esconder un
  botón no es un control de acceso.

Modelo de seguridad, explícito: esto protege contra un empleado deshonesto, no
contra un atacante técnico. La base es un SQLite en la misma PC.

### Lector de barras

Un lector se comporta como un teclado que escribe muy rápido. `ScanLineEdit`
acepta Enter, Enter numérico y Tab como terminadores de lectura. Exige una
ráfaga completa de al menos seis caracteres, sin espacios; reinicia la
medición al editar, perder foco o superar 50 ms entre teclas. Los códigos
internos más cortos se resuelven igualmente al dar Enter.

El POS espera 160 ms antes de buscar sugerencias para evitar consultar cada
prefijo de una lectura. Enter resuelve primero el código exacto y después la
selección de sugerencias del texto actual. El texto se convierte a mayúsculas.
Cerrar una sesión detiene temporizadores y destruye su ventana; los widgets
retirados de un layout permanecen ocultos con su padre hasta `deleteLater()`.

### Otras

| Decisión | Por qué |
|----------|---------|
| `SaleItem.unit_cost` congelado al vender | El monolito calculaba la utilidad histórica con el costo *actual*, así que los reportes de meses pasados cambiaban solos al resurtir |
| `LoanPayment` como tabla | Antes sólo se acumulaba `amount_paid`; no había forma de saber cuándo ni cuánto abonó el cliente |
| `Customer` como catálogo | El fiado guardaba el nombre como texto libre; Eleventa sí tiene clientes |
| `stock` y `quantity` como `Float` | Para vender a granel (kilos, metros) |
| Base en `%APPDATA%\Zyra` | El monolito escribía en el directorio de trabajo; `C:\Program Files` es de sólo lectura |
| Datos demo opt-in | Antes se sembraban solos: una tienda real arrancaba con peluches inventados |
| WAL + `foreign_keys=ON` | Menos corrupción en los cortes de luz de una tiendita |

---

## Desarrollo

```bash
./setup_env_bash.sh          # macOS/Linux
conda activate zyra_312_dev
```

### Desde VSCode

`.vscode/launch.json` trae cinco configuraciones listas (F5):

- **Zyra — normal**
- **Zyra — debug + datos demo** → log en DEBUG, base desechable en `.zyra-dev/`
- **Zyra — debug + SQL** → además imprime cada consulta
- **Pruebas**
- **Migración — inspeccionar FDB**

### Desde la terminal

```bash
zyra --demo --debug                   # con datos y log completo
zyra --log-sql                        # ver cada query
zyra --data-dir /tmp/prueba           # base desechable
pytest                                # 578 pruebas
ruff check src/zyra tests build
```

### Logs

Consola con colores y `archivo:línea`, más dos archivos en la carpeta de datos:

- `logs/zyra.log` — todo, rotación 10 MB, 60 días.
- `logs/errores.log` — sólo errores. **Es lo que hay que pedirle a un cliente
  que reporta un problema**: son unas líneas, no 10 MB.

`setup_logging()` instala hooks para excepciones no capturadas y redirige los
mensajes internos de Qt a loguru — una excepción dentro de un slot de Qt no
propaga a ningún `except` y se perdería.

### Usuarios de prueba (`--demo`)

| Usuario | PIN | Rol |
|---------|-----|-----|
| ADMIN | 1234 | Administrador |
| JUANA | 5678 | Cajero |

### Variables de entorno

| Variable | Efecto |
|----------|--------|
| `ZYRA_DATA_DIR` | Carpeta de datos alternativa |
| `ZYRA_DATABASE_URL` | URL SQLAlchemy completa |
| `ZYRA_LOG_LEVEL` | Nivel de log sin tocar argumentos |
| `QT_QPA_PLATFORM=offscreen` | Correr la UI sin pantalla (CI) |

---

## Migración desde Eleventa

**El detalle que define el diseño:** `PDVDATA.FDB` es Firebird **ODS 11.0**; el
Firebird instalado en esta Mac es **5.0 (ODS 13.1)**. Al abrirlo:

```
unsupported on-disk structure for file PDVDATA.FDB; found 11.0, support 13.1
```

No es driver ni credenciales: un motor Firebird nuevo no lee archivos de uno
viejo. Hace falta **Firebird 2.5** — que la PC del cliente ya tiene, embebido
dentro de Eleventa.

```
  [extract] ──→ staging.db ──→ [profile] ──→ perfil.json ──→ [load] ──→ zyra.db
   ↑ Firebird 2.5                ↑ sin dependencias externas, repetible
```

Detalle completo y checklist: **[docs/MIGRACION_ELEVENTA.md](docs/MIGRACION_ELEVENTA.md)**.

⚠️ El esquema real de Eleventa aún no se ha leído. `mapping.py` declara
candidatos y los resuelve contra lo que exista; las pruebas validan el
resolvedor contra un esquema **simulado**. Falta correr el `extract` real.

---

## Compilación

**No hay cross-compilación de macOS a Windows** — Nuitka compila a C y necesita
el toolchain del sistema anfitrión.

```bash
python build/build_macos.py            # Zyra.app, para probar en la Mac
python build\build_windows.py          # sólo desde Windows
```

Los dos comparten `build/_common.py`. El **ícono es opcional**: si
`assets/icon.ico` (o `.icns`) no existe, compila igual y sólo avisa.

El workflow de GitHub (`.github/workflows/build-windows.yml`) es **manual a
propósito** (`workflow_dispatch`): no corre en cada push ni en cada tag.

Nuitka sobre PyInstaller por arranque más rápido y porque el bytecode no se
recupera con un unzip + decompilador, lo que importa en una app de pago único.

---

## Pendientes

**Lo que falta de lo pedido**
- Compilar y probar el binario en Windows.

**Producto**
- Impresión de tickets (ESC/POS).
- Confirmar en una instalación real de Eleventa las teclas que su documentación
  no menciona (F7, F8, F9, F11): ver la tabla en `config/shortcuts.py`.
- Ticket pendiente con nombre (Eleventa F6); aquí F6 salta al primer ticket libre.

**Técnico**
- Las migraciones de esquema son propias, no Alembic. `zyra/data/migrations.py`
  compara el modelo contra la base al abrir y aplica tablas, columnas e índices
  que falten, con respaldo previo. **No** cambia tipos, renombra ni borra: eso
  se reporta para que lo decida un humano. Alcanza mientras el esquema sólo
  crezca, que es lo que ha pasado; el día que haya que convertir datos, Alembic.
- La pantalla de bitácora no existe: el servicio se consulta desde código.
- Respaldo en la nube no implementado; `StorageBackend` deja el hueco listo.
- Pruebas de UI con sesiones dueño/cajero, teclas reales de Qt, lector
  simulado, búsquedas, cancelaciones, cuatro carritos y estados vacíos;
  revisión de desbordes en cuatro resoluciones. Falta validar periféricos y
  escala real de Windows.
- `InsightsView` recalcula todo al entrar; con años de datos habría que cachear.

---

## Respaldos, seguridad y rendimiento

Cada uno tiene su documento; aquí sólo el resumen de las decisiones.

**Respaldos** — Todo el negocio en un `.zyrabak` (ZIP con la base, los ajustes
y un manifiesto con checksum SHA-256). Se copia con la API de respaldo en línea
de SQLite, así que funciona con la app abierta. Antes de restaurar se verifica
el archivo y se respalda lo que había. Ver [docs/RESPALDOS.md](docs/RESPALDOS.md).

**Seguridad** — Protege contra un empleado deshonesto, no contra un atacante
técnico: la base es un SQLite en la misma PC. PINs con PBKDF2 (100 000
iteraciones, sal por usuario), bloqueo de 5 minutos tras varios intentos,
expiración de sesión **opcional** (apagada por defecto: el control real es el
corte de caja) y bitácora de auditoría no editable desde la app. Los permisos se
revisan en los servicios: Reportes exige `ver_reportes`, editar un precio exige
`cambiar_precio` y la existencia sólo cambia con movimientos que quedan en el
historial. Ver
[docs/SEGURIDAD.md](docs/SEGURIDAD.md).

**Rendimiento** — El cuello de botella era N+1: el inventario hacía 3 013
consultas para 3 000 productos. Con carga anticipada centralizada en
`_products()` son 7 consultas y 5× más rápido. Ver
[docs/RENDIMIENTO.md](docs/RENDIMIENTO.md).

---

## Convenciones

- **Idioma:** comentarios y textos en español; identificadores de Python en
  inglés (`sale_price`, `list_pending`).
- **Errores de negocio:** excepciones propias por servicio (`SaleError`,
  `CatalogError`, `LoanError`, `StockError`, `AuthError`). La UI las atrapa y
  muestra un mensaje entendible; las inesperadas van a `logger.exception`.
- **Datos entre capas:** `services/` devuelve dataclasses (`ProductRow`,
  `LoanRow`), no instancias ORM. Evita `DetachedInstanceError`.
- **Estilo:** nunca `setStyleSheet()` con colores literales en un widget. Va en
  `theme.py` y `stylesheet.py`.
- **Después de tocar código:** `graphify update .`


### Acceso a la demo y configuración cerrada

`python demo.py` y el perfil VSCode «Zyra — DEMO: un año de transacciones»
abren `.zyra-demo-anio`, ignorando overrides heredados de base. Login ROSA / 5829;
entrada en Dashboard → Año y marca DEMO en título y dashboard. La siembra no
se repite con ventas existentes. `--demo` básico usa `.zyra-demo`.

`config/settings.py:PRESET_OPTIONS` comparte opciones entre UI y validación.
Carga recuperable ante JSON inválido, tipos erróneos o valores fuera de lista;
guardado por reemplazo atómico y rechazo de valores no admitidos. La vista
no cambia la caché si falla el guardado. El dashboard aplica su intervalo
al volver a entrar; sesión y checkpoint necesitan volver a iniciar sesión.


### Dashboard y análisis visual

Sidebar **Análisis**; título **Análisis del negocio**. `InsightsView` conserva
su nombre interno. Dashboard usa tres columnas: evolución, dona de categorías
brutas y lista desplegable de atención; se elimina el carrusel. Semáforo textual
rojo/Urgente, amarillo/Revisar y verde/En orden. Pulsar una cabecera despliega
el detalle; su botón navega. Los avisos reflejan el estado actual del negocio,
independientemente del período de ventas seleccionado.

`ui/widgets/alerts.py` conserva widgets por `Alert.key`, ordena por prioridad y
mantiene foco, expansión y scroll durante el refresco. Texto literal ajustado
al ancho; sin desplazamiento horizontal. Cabeceras operables con Espacio/Enter;
acciones con Tab/Espacio. La lista es el único `QScrollArea` del dashboard.

`CategoryDonut` comparte gráfica y leyenda; categorías largas se eliden con
nombre completo en tooltip y descripción accesible. `BusinessOverview`
serializable reúne métricas, comparación temporal, categorías y hallazgos;
requiere `ver_insights`. Ventas/utilidad y el hallazgo de gastos descuentan
reembolsos. Donas brutas y resultado estimado están identificados; no se
confunde resultado contable con efectivo disponible.

**Iteración de gráficas (1 de octubre de 2026):** `MplCanvas.draw()` mide los
textos con el renderer y evita recortes/superposición al cambiar de tamaño.
Las barras muestran importes directos según el espacio; ratón y flechas permiten
consultar cada importe exacto. Inicio/Fin recorren los extremos; la selección
tiene borde y se conserva al refrescar la misma serie. No se crean consultas
adicionales al interactuar: se usan los datos de la instantánea cargada.

La dona ajusta el total a su hueco y considera la escala de Qt para determinar
si hay espacio para los porcentajes interiores. La leyenda siempre muestra
porcentaje con un decimal e importe abreviado, con cifras exactas en tooltip;
los nombres se escapan como texto en esa ayuda. No depende sólo del color.
Las pruebas de gráficas comprueban límites, superposición, teclado, refresco,
segmentos pequeños y cambio de período. Las de layout comprueban espacio
interior, márgenes y selección de Hoy/Semana/Mes/Año.

Verificación de esta iteración: **589 pruebas aprobadas** en la suite completa,
Ruff general y reglas de seguridad sobre el componente limpios; gráficas
verificadas al 125% y 200%. Demo revisada en las cuatro resoluciones objetivo
con datos temporales. La validación física en Windows sigue pendiente.
### Conciliación financiera (punto 3, 1 de octubre de 2026)

`core/periods.py` centraliza límites locales `[start, end)`, sin fechas futuras.
Cada llamada captura una hora de corte. Dashboard y presets Hoy/Mes/Año de
Reportes comparten ventanas; Análisis incluye días de calendario hasta hoy
parcial, como los rangos equivalentes de Reportes. Se comparan tramos de igual
duración; meses/años anteriores más cortos nunca invaden el período actual.

`services/financial_summary.py` centraliza ventas netas, costo histórico y
devoluciones por su fecha de registro. Ticket promedio = ventas netas / tickets
originales, o cero sin tickets. Fiados son ventas; sus abonos y préstamos
independientes no se suman. Utilidad = ventas netas − costo vendido + costo
devuelto; resultado estimado = utilidad − gastos.

Series, ranking y formas de pago usan movimientos netos. Categorías siguen
siendo brutas, después de descuentos y antes de devoluciones; descuentos y
costo devuelto se reparten proporcionalmente en el ranking. Las últimas ventas
se filtran al período y mantienen sus importes originales.

`read_scope()` fija una instantánea mediante `BEGIN` en SQLite WAL y permite
escrituras concurrentes. Los hallazgos del resumen de Análisis comparten esa
lectura y hora de corte. Las alertas operativas describen el estado actual;
se consultan por separado.

Sin ventas netas positivas, `margin_pct` es `None`. Las tendencias omiten una
base anterior cero/negativa. Si algún método tiene saldo negativo o el total
no es positivo, `PaymentShare.share_pct` es `None`; la UI conserva los importes
y oculta barras/porcentajes. Devoluciones sin ventas nuevas no se tratan como
datos vacíos; las gráficas permiten valores negativos y el detalle los conserva.

Dashboard requiere `vender`; todas las entradas públicas de Análisis requieren
`ver_insights`; Reportes exige `ver_reportes`. Cajeros siguen sin recibir
utilidad en los DTO. Nuevos metadatos y campos opcionales conservan la
serialización sin Qt para un cliente futuro.

Verificación vigente: **615 pruebas aprobadas**, Ruff general y seguridad en
código modificado limpios; sintaxis y diff comprobados. Gráficas verificadas
al 125% y 200%; demo anual y devoluciones revisadas en 940×620, 1280×720,
1366×768 y 1920×1080. Todas las bases usadas son temporales.

Próximo punto del plan: **Productos más vendidos**, con su dashboard propio.
La jerarquía visual de tarjetas, el PDF único y la optimización final continúan
pendientes. No hay commits ni cambios en GitHub.
