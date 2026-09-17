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
| Roles y permisos | ✅ Admin / cajero, con bloqueo en los servicios |
| 4 carritos simultáneos | ✅ |
| Alta rápida en caja | ✅ Con autocompletado y código interno automático |
| Multicódigo (caso Hot Wheels) | ✅ |
| Precio a stock nuevo vs. todo | ✅ Con activación automática |
| Lector de barras | ✅ Detecta escaneo vs. tecleo |
| Insights del negocio | ✅ 8 generadores |
| Migración Eleventa | ✅ Herramienta lista; ⚠️ falta el `extract` real |
| Compilación Mac y Windows | ✅ Scripts; ⚠️ sin ejecutar todavía |
| Respaldo/restauración portable | ✅ `.zyrabak` con checksum y CLI |
| Auditoría, bloqueo y expiración | ✅ |
| Rendimiento | ✅ Catálogo 5× más rápido, N+1 eliminados |
| Migración automática de esquema | ✅ Con respaldo previo, probada sobre una base real |
| Pruebas | ✅ 337 |
| Guía de pantallas para usuarios | ✅ [PANTALLAS.md](PANTALLAS.md) |
| **Impresión de códigos en PDF** | ❌ **No implementada** |
| Impresión de tickets | ❌ No implementada |

---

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
  cada píxel), `FlowLayout` (salta de línea solo), `ResponsiveGrid`.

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
│   └── insights_service.py   Observaciones accionables
├── ui/
│   ├── stylesheet.py         QSS global
│   ├── responsive.py         Breakpoints, FlowLayout, ResponsiveGrid
│   ├── main_window.py        Sidebar + stack + permisos
│   ├── icons.py              Nombres del negocio → íconos Phosphor
│   ├── widgets/              buttons · cards · charts · inputs · tables
│   │                         · shortcut_bar
│   ├── dialogs/              login · payment · product · quick_product
│   │                         · stock_entry · abono · cash · credit
│   │                         · barcodes · users · quick_tools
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
2. **Alta rápida desde la caja** (`QuickProductDialog`, tecla F2): nombre,
   precio y categoría, con autocompletado sobre lo que ya existe. El cajero
   puede hacerlo sin ser administrador — negárselo lo obligaría a cobrar por
   fuera.

Falta la impresión del listado en PDF y de etiquetas de código de barras.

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
cobrarle de más al cliente por la mercancía vieja.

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

Un lector se comporta como un teclado que escribe muy rápido y termina con
Enter. `ScanLineEdit` mide la mediana del intervalo entre teclas (≤50 ms =
escáner) para distinguirlo, porque cada entrada quiere algo distinto: escaneado
→ al carrito sin preguntar; tecleado → sugerencias mientras escribe.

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
pytest                                # 337 pruebas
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
- **Impresión en PDF** del listado de productos con sus códigos internos, y
  etiquetas de código de barras reimprimibles. No implementado.

**Producto**
- Impresión de tickets (ESC/POS).
- Asistente de primer arranque (dueño con correo y contraseña, o desde un
  respaldo). Hoy se crea `ADMIN` con PIN 1234 y se pide cambiarlo.
- Verificar tecla por tecla el mapa F1–F12 contra una instalación real de
  Eleventa (`config/shortcuts.py`).

**Técnico**
- Las migraciones de esquema son propias, no Alembic. `zyra/data/migrations.py`
  compara el modelo contra la base al abrir y aplica tablas, columnas e índices
  que falten, con respaldo previo. **No** cambia tipos, renombra ni borra: eso
  se reporta para que lo decida un humano. Alcanza mientras el esquema sólo
  crezca, que es lo que ha pasado; el día que haya que convertir datos, Alembic.
- La pantalla de bitácora no existe: el servicio se consulta desde código.
- Respaldo en la nube no implementado; `StorageBackend` deja el hueco listo.
- Pocas pruebas de UI: los atajos repetidos y los íconos sí se prueban; las
  pantallas se revisan con capturas `QT_QPA_PLATFORM=offscreen`.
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
