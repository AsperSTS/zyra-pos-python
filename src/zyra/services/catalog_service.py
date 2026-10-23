"""Catálogo: altas, búsquedas, códigos y stock.

Todo el texto se guarda en MAYÚSCULAS (ver `zyra.core.text`) para que el mismo
producto no acabe capturado de tres formas distintas.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import case, func, or_
from sqlalchemy.orm import Query, joinedload, selectinload

from zyra.core.money import line_pesos, sum_pesos
from zyra.core.serialization import Serializable
from zyra.core.text import normalize_barcode, search_key, upper
from zyra.data.database import session_scope
from zyra.data.models import Category, Product, ProductBarcode
from zyra.data.models.catalog import CODE_BARCODE, CODE_INTERNAL, UNIT_PIECE
from zyra.services import auth_service

#: Rango de los códigos internos de 4 dígitos. Empiezan en 1000 para que
#: siempre tengan 4 dígitos y no se confundan con cantidades al teclearlos.
INTERNAL_CODE_MIN = 1000
INTERNAL_CODE_MAX = 9999


class CatalogError(Exception):
    """Error de negocio del catálogo (código duplicado, precio inválido...)."""


class OutOfInternalCodes(CatalogError):
    """Se agotaron los 9 000 códigos internos posibles."""


@dataclass(frozen=True)
class ProductRow(Serializable):
    """Snapshot plano de un producto.

    Las vistas guardaban instancias ORM después de cerrar la sesión y luego
    tocaban `p.category.name`, lo que revienta con DetachedInstanceError en
    cuanto se activa el lazy-load. Un dataclass evita todo ese problema.
    """

    id: int
    barcode: str
    internal_code: str | None
    code_type: str
    name: str
    description: str
    cost_price: float
    sale_price: float
    stock: float
    stock_min: float
    unit: str
    category_id: int | None
    category_name: str
    active: bool
    next_sale_price: float | None = None
    next_price_at_stock: float | None = None
    extra_barcodes: tuple[str, ...] = field(default_factory=tuple)
    #: False = no se conoce el costo (`cost_price` vale 0.0 sólo para mostrarlo; no es un costo real).
    cost_known: bool = True

    @property
    def display_code(self) -> str:
        return self.internal_code or self.barcode

    @property
    def margin_pct(self) -> float | None:
        """Margen sobre el precio; `None` si no se conoce el costo."""
        if not self.cost_known:
            return None
        if not self.sale_price:
            return 0.0
        return (self.sale_price - self.cost_price) / self.sale_price * 100

    @property
    def is_low_stock(self) -> bool:
        return self.stock <= self.stock_min

    @property
    def has_pending_price(self) -> bool:
        return self.next_sale_price is not None

    @property
    def barcode_count(self) -> int:
        return 1 + len(self.extra_barcodes)


def _products(session) -> Query:
    """Consulta de productos con las relaciones ya cargadas.

    **Usar siempre esto en vez de `session.query(Product)`** cuando el
    resultado vaya a pasar por `_to_row`. Sin las dos opciones de carga, cada
    fila dispara dos consultas más (su categoría y sus códigos alternos): un
    catálogo de 3 000 productos hacía 3 013 consultas y tardaba medio segundo.
    Con esto son 3 consultas y ~40 ms.

    - `joinedload` para la categoría: es uno-a-uno, sale en el mismo SELECT.
    - `selectinload` para los códigos: es uno-a-muchos, y con un JOIN
      duplicaría la fila del producto por cada código.
    """
    return session.query(Product).options(
        joinedload(Product.category),
        selectinload(Product.extra_barcodes),
    )


def _to_row(product: Product) -> ProductRow:
    return ProductRow(
        id=product.id,
        barcode=product.barcode,
        internal_code=product.internal_code,
        code_type=product.code_type or CODE_BARCODE,
        name=product.name,
        description=product.description or "",
        cost_price=product.cost_price or 0.0,  # para mostrar; `cost_known` dice si es real o desconocido
        cost_known=product.cost_price is not None,
        sale_price=product.sale_price or 0.0,
        stock=product.stock or 0.0,
        stock_min=product.stock_min or 0.0,
        unit=product.unit or UNIT_PIECE,
        category_id=product.category_id,
        category_name=product.category.name if product.category else "SIN CATEGORÍA",
        active=bool(product.active),
        next_sale_price=product.next_sale_price,
        next_price_at_stock=product.next_price_at_stock,
        extra_barcodes=tuple(b.barcode for b in product.extra_barcodes),
    )


# ── Búsqueda ─────────────────────────────────────────────────────────────


def last_known_cost(name: str) -> float | None:
    """Último costo conocido de un artículo, por nombre. Sirve para sugerirlo al volver a venderlo o comprarlo.

    Primero busca un producto de catálogo con ese nombre y costo; si no hay, la última línea de venta con ese nombre y costo
    (un producto común que ya se vendió antes). `None` si nunca se supo.
    """
    from zyra.data.models import Sale, SaleItem

    key = search_key(name)
    if not key:
        return None
    with session_scope() as db:
        cost = (
            db.query(Product.cost_price)
            .filter(Product.search_name == key, Product.cost_price.isnot(None), Product.cost_price > 0)
            .order_by(Product.id.desc())
            .limit(1)
            .scalar()
        )
        if cost is None:
            cost = (
                db.query(SaleItem.unit_cost)
                .join(Sale, SaleItem.sale_id == Sale.id)
                .filter(func.upper(SaleItem.name) == upper(name), SaleItem.unit_cost.isnot(None), SaleItem.unit_cost > 0)
                .order_by(SaleItem.id.desc())
                .limit(1)
                .scalar()
            )
    return None if cost is None else float(cost)


@dataclass(frozen=True)
class SaleHistory(Serializable):
    """Lo que ya se sabe de algo por cómo se ha vendido: así el producto común APRENDE de las ventas anteriores."""

    name: str
    times_sold: int  # líneas vendidas con ese nombre
    unregistered: int  # de ellas, las que no tienen producto de catálogo (producto común, o los datos de Eleventa)
    last_price: float
    last_cost: float | None  # None = nunca se supo el costo


#: Cuántas veces se vende algo sin registrar antes de proponer hacerlo producto.
PROMOTE_AFTER = 3


def sale_history(name: str) -> SaleHistory | None:
    """Último precio y costo con que se vendió algo con ese nombre, o `None` si nunca se ha vendido.

    La coincidencia por nombre ignora mayúsculas (las letras con acento o la Ñ se comparan tal cual).
    """
    from zyra.data.models import Sale, SaleItem

    key = upper(name)
    if not key:
        return None
    with session_scope() as db:
        match = func.upper(SaleItem.name) == key
        lines = db.query(func.count(SaleItem.id), func.count(case((SaleItem.product_id.is_(None), 1)))).join(
            Sale, SaleItem.sale_id == Sale.id).filter(match).one()
        if not lines[0]:
            return None
        last = (
            db.query(SaleItem.list_price, SaleItem.unit_price)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(match)
            .order_by(Sale.date.desc(), SaleItem.id.desc())
            .first()
        )
        known = (
            db.query(SaleItem.unit_cost)
            .join(Sale, SaleItem.sale_id == Sale.id)
            .filter(match, SaleItem.unit_cost.isnot(None), SaleItem.unit_cost > 0)
            .order_by(Sale.date.desc(), SaleItem.id.desc())
            .limit(1)
            .scalar()
        )
    # El precio de lista, no el ya descontado: un descuento de un día no debe volverse el precio del producto.
    return SaleHistory(key, int(lines[0]), int(lines[1] or 0), float(last[0] or last[1]), None if known is None else float(known))


@dataclass(frozen=True)
class PromotionCandidate(Serializable):
    name: str
    times_sold: int
    last_price: float
    last_cost: float | None


def promotion_candidates(min_count: int = PROMOTE_AFTER, limit: int = 50) -> list[PromotionCandidate]:
    """Lo que se vende seguido sin estar registrado: candidatos a "¿lo hago producto?", de más a menos vendido."""
    from zyra.data.models import SaleItem

    with session_scope() as db:
        rows = (
            db.query(SaleItem.name, func.count(SaleItem.id))
            .filter(SaleItem.product_id.is_(None), SaleItem.name != "")
            .group_by(SaleItem.name)
            .all()
        )
        registered = {row[0] for row in db.query(Product.name).all()}
    counts: dict[str, int] = {}
    for name, count in rows:
        counts[upper(name)] = counts.get(upper(name), 0) + int(count)  # "Bolsa" y "BOLSA" son lo mismo
    names = [n for n, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if c >= min_count and n not in registered]
    result = []
    for name in names[:limit]:
        history = sale_history(name)
        if history is not None:
            result.append(PromotionCandidate(name, counts[name], history.last_price, history.last_cost))
    return result


def _link_history(session, product: Product) -> int:
    """Las ventas anteriores de algo sin producto pasan a ser de este producto. El nombre y código vendidos no cambian."""
    from zyra.data.models import SaleItem

    return (
        session.query(SaleItem)
        .filter(SaleItem.product_id.is_(None), func.upper(SaleItem.name) == product.name)
        .update({SaleItem.product_id: product.id}, synchronize_session=False)
    )


def promote_to_product(name: str, sale_price: float | None = None, cost_price: float | None = None) -> ProductRow:
    """"¿Lo hago producto?": crea el producto con lo aprendido de sus ventas y le junta su historial.

    Entra con existencia 0 (no se sabe cuánto queda); el precio y el costo son los últimos con que se vendió, salvo
    que se indiquen.
    """
    auth_service.require("alta_rapida_producto")
    history = sale_history(name)
    if history is None:
        raise CatalogError("Eso nunca se ha vendido: no hay nada que aprender.")
    name = history.name
    price = sale_price if sale_price is not None else history.last_price
    cost = cost_price if cost_price is not None else history.last_cost
    if price <= 0:
        raise CatalogError("El precio de venta debe ser mayor a cero.")
    code = next_internal_code()
    with session_scope(write=True) as session:
        if session.query(Product.id).filter(Product.name == name).first():
            raise CatalogError(f"Ya existe un producto llamado {name}.")
        product = Product(
            barcode=code, internal_code=code, code_type=CODE_INTERNAL, name=name, search_name=search_key(name),
            sale_price=price, cost_price=cost, stock=0.0, stock_min=0, created_by_id=auth_service.current_user_id(),
        )
        session.add(product)
        session.flush()
        linked = _link_history(session, product)
        logger.info(f"Producto común promovido: {name} → código {code} ({linked} ventas anteriores)")
        return _to_row(product)


def find_by_code(code: str) -> ProductRow | None:
    """Resuelve un código exacto: principal, interno o alterno.

    Es lo que corre cuando el lector de barras dispara. Busca en los tres
    lugares porque un Hot Wheels puede llegar con cualquiera de sus códigos.
    """
    code = normalize_barcode(code)
    if not code:
        return None

    with session_scope() as session:
        product = (
            _products(session)
            .filter(
                Product.active.is_(True),
                or_(Product.barcode == code, Product.internal_code == code),
            )
            .first()
        )
        if product is None:
            alias = (
                session.query(ProductBarcode)
                .filter(ProductBarcode.barcode == code)
                .first()
            )
            if alias is not None:
                product = session.get(Product, alias.product_id)
                if product is not None and not product.active:
                    product = None
        return _to_row(product) if product else None


def find_for_sale(term: str) -> ProductRow | None:
    """Lo que se escribió en la caja: primero como código, luego como nombre."""
    term = (term or "").strip()
    if not term:
        return None

    exact = find_by_code(term)
    if exact is not None:
        return exact

    key = search_key(term)
    with session_scope() as session:
        product = (
            _products(session)
            .filter(Product.active.is_(True), Product.search_name.like(f"%{key}%"))
            .order_by(Product.name)
            .first()
        )
        return _to_row(product) if product else None


def search_products(term: str, limit: int = 8) -> list[ProductRow]:
    """Autocompletado del buscador del POS."""
    term = (term or "").strip()
    if len(term) < 2:
        return []

    key = search_key(term)
    code = normalize_barcode(term)
    with session_scope() as session:
        results = (
            _products(session)
            .filter(
                Product.active.is_(True),
                or_(
                    Product.search_name.like(f"%{key}%"),
                    Product.barcode.like(f"{code}%"),
                    Product.internal_code.like(f"{code}%"),
                ),
            )
            .order_by(Product.name)
            .limit(limit)
            .all()
        )
        return [_to_row(p) for p in results]


def suggest_names(prefix: str, limit: int = 8) -> list[str]:
    """Nombres existentes que empiezan parecido.

    Es lo que hace que el catálogo se mantenga homogéneo: al escribir "COCA",
    el cajero ve "COCA COLA 600ML" ya existente en vez de crear
    "COCA COLA 600 ML" como producto nuevo.
    """
    prefix = (prefix or "").strip()
    if len(prefix) < 2:
        return []

    key = search_key(prefix)
    with session_scope() as session:
        rows = (
            session.query(Product.name)
            .filter(Product.search_name.like(f"%{key}%"))
            .order_by(Product.name)
            .limit(limit)
            .all()
        )
        return [row[0] for row in rows]


def list_products(
    search: str = "",
    category_id: int | None = None,
    include_inactive: bool = False,
    only_low_stock: bool = False,
) -> list[ProductRow]:
    with session_scope() as session:
        query = _products(session)
        if not include_inactive:
            query = query.filter(Product.active.is_(True))
        if search:
            key = search_key(search)
            code = normalize_barcode(search)
            query = query.filter(
                or_(
                    Product.search_name.like(f"%{key}%"),
                    Product.barcode.like(f"%{code}%"),
                    Product.internal_code.like(f"%{code}%"),
                )
            )
        if category_id is not None and category_id != -1:
            query = query.filter(Product.category_id == category_id)
        if only_low_stock:
            query = query.filter(Product.stock <= Product.stock_min)
        return [_to_row(p) for p in query.order_by(Product.name).all()]


def get_product(product_id: int) -> ProductRow | None:
    with session_scope() as session:
        product = _products(session).filter(Product.id == product_id).first()
        return _to_row(product) if product else None


def low_stock_products(limit: int = 8) -> list[ProductRow]:
    with session_scope() as session:
        results = (
            _products(session)
            .filter(Product.stock <= Product.stock_min, Product.active.is_(True))
            .order_by(Product.stock.asc())
            .limit(limit)
            .all()
        )
        return [_to_row(p) for p in results]


# ── Códigos internos ─────────────────────────────────────────────────────


def next_internal_code() -> str:
    """Un código de 4 dígitos libre.

    Se toma al azar, no secuencial: si fueran 1000, 1001, 1002…, teclear un
    dígito de más en la caja daría con otro producto real. Salteados, un error
    de tecleo casi siempre no encuentra nada.
    """
    with session_scope() as session:
        used = {
            row[0]
            for row in session.query(Product.internal_code)
            .filter(Product.internal_code.isnot(None))
            .all()
        }

    total = INTERNAL_CODE_MAX - INTERNAL_CODE_MIN + 1
    if len(used) >= total:
        raise OutOfInternalCodes(
            "Se acabaron los códigos internos de 4 dígitos. "
            "Desactiva productos que ya no manejas."
        )

    for _ in range(200):
        candidate = str(random.randint(INTERNAL_CODE_MIN, INTERNAL_CODE_MAX))
        if candidate not in used:
            return candidate

    # Con el catálogo casi lleno, el azar deja de servir: se busca en orden.
    for number in range(INTERNAL_CODE_MIN, INTERNAL_CODE_MAX + 1):
        if str(number) not in used:
            return str(number)
    raise OutOfInternalCodes("Se acabaron los códigos internos de 4 dígitos.")


# ── Altas y ediciones ────────────────────────────────────────────────────


def quick_create(
    name: str,
    sale_price: float,
    category_id: int | None = None,
    cost_price: float | None = None,
    stock: float = 1.0,
    require_cost: bool = True,
    barcode: str = "",
) -> ProductRow:
    """Alta en plena venta de algo que llegó sin código — el *producto común*.

    Si viene `barcode` (se escaneó algo que no estaba registrado), se guarda
    **ese** código en vez de inventar uno interno. Antes se tiraba: el
    producto quedaba con un código de 4 dígitos y al escanearlo la siguiente
    vez la app volvía a decir "no está registrado".

    Es el caso del cliente parado en el mostrador con un comal: hay que
    cobrarlo ya. Se pide lo mínimo, se le asigna un código interno solo, y se
    sigue vendiendo.

    **El costo es obligatorio.** En un negocio informal, la mayor parte del
    catálogo puede entrar por aquí; si el costo se queda en cero, la utilidad
    que reporta la app es el precio de venta completo y todos los números del
    negocio quedan inflados. Es el error que hace inútiles los reportes.

    `require_cost=False` sólo para la importación desde Eleventa, donde el
    costo puede no venir en el origen.
    """
    auth_service.require("alta_rapida_producto")

    name = upper(name)
    if not name:
        raise CatalogError("El nombre es obligatorio.")
    if sale_price <= 0:
        raise CatalogError("El precio de venta debe ser mayor a cero.")
    if require_cost and (cost_price is None or cost_price <= 0):
        raise CatalogError(
            "Falta el costo. Sin él, la utilidad se reportaría como el precio completo de venta "
            "y las cifras del negocio quedarían infladas."
        )
    if cost_price is not None and cost_price > sale_price:
        raise CatalogError(
            f"El costo ({cost_price:.2f}) es mayor que el precio de venta "
            f"({sale_price:.2f}): cada pieza se vendería con pérdida. Revise los datos."
        )
    if stock <= 0:
        raise CatalogError("Las unidades deben ser mayores que cero.")

    barcode = normalize_barcode(barcode or "")
    code = barcode or next_internal_code()
    with session_scope() as session:
        if barcode and (
            session.query(Product.id).filter(Product.barcode == barcode).first()
            or session.query(ProductBarcode.id).filter(ProductBarcode.barcode == barcode).first()
        ):
            raise CatalogError(f"El código {barcode} ya es de otro producto.")
        existing = (
            session.query(Product).filter(Product.name == name).first()
        )
        if existing is not None:
            raise CatalogError(
                f"Ya existe un producto llamado {name} "
                f"(código {existing.display_code}). Búscalo en vez de crearlo."
            )

        product = Product(
            barcode=code,
            internal_code=None if barcode else code,
            code_type=CODE_BARCODE if barcode else CODE_INTERNAL,
            name=name,
            search_name=search_key(name),
            sale_price=sale_price,
            cost_price=cost_price,
            stock=stock,
            stock_min=0,
            category_id=category_id,
            created_by_id=auth_service.current_user_id(),
        )
        session.add(product)
        session.flush()
        _link_history(session, product)  # si ya se había vendido sin registrar, su historial se junta con el producto
        logger.info(f"Alta rápida: {name} → código interno {code}")
        return _to_row(product)


def create_product(data: dict, assign_internal_code: bool = False) -> int:
    """Alta completa desde Inventario.

    `assign_internal_code=True` para artículos sin código de fábrica.
    """
    auth_service.require("editar_producto")
    data = _normalize(data)

    if assign_internal_code and not data.get("barcode"):
        code = next_internal_code()
        data["barcode"] = code
        data["internal_code"] = code
        data["code_type"] = CODE_INTERNAL

    _validate(data)

    with session_scope() as session:
        if session.query(Product).filter(Product.barcode == data["barcode"]).first():
            raise CatalogError(f"Ya existe un producto con el código {data['barcode']}.")
        product = Product(**data)
        session.add(product)
        session.flush()
        logger.info(f"Producto creado: {product.name}")
        return product.id


def update_product(product_id: int, data: dict) -> None:
    """Edita un producto desde Inventario.

    **La existencia no se toca aquí.** Antes el formulario de edición la
    sobreescribía directo: 50 piezas se volvían 80 sin dejar rastro de quién
    ni por qué, y el corte de inventario no cuadraba nunca. Ahora la
    existencia sólo cambia con una entrada, merma o ajuste de
    `stock_service`, que quedan en el historial.

    **Los precios sí, pero con historial.** Si cambian, se registran como un
    cambio de precio (y se exige el permiso `cambiar_precio`), igual que
    cuando se cambian al recibir mercancía.
    """
    auth_service.require("editar_producto")
    data = _normalize(data)
    data.pop("stock", None)
    _validate(data)
    new_sale = data.pop("sale_price", None)
    new_cost = data.pop("cost_price", None)

    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            raise CatalogError("El producto ya no existe.")
        clash = (
            session.query(Product)
            .filter(Product.barcode == data["barcode"], Product.id != product_id)
            .first()
        )
        if clash:
            raise CatalogError(f"El código {data['barcode']} ya pertenece a {clash.name}.")

        sale_changed = new_sale is not None and abs(new_sale - (product.sale_price or 0.0)) > 0.004
        cost_changed = new_cost is not None and abs(new_cost - (product.cost_price or 0.0)) > 0.004
        price_changed = sale_changed or cost_changed
        # Antes de tocar nada: sin permiso no debe quedar una edición a medias.
        if price_changed:
            auth_service.require("cambiar_precio")

        for key, value in data.items():
            setattr(product, key, value)
        current_sale = product.sale_price
        logger.info(f"Producto editado: {product.name}")

    if price_changed:
        from zyra.services import stock_service
        from zyra.services.stock_service import PRICE_ALL

        stock_service.change_price(
            product_id,
            new_sale if new_sale is not None else current_sale,
            PRICE_ALL,
            new_cost_price=new_cost,
            reason="Editado desde Inventario",
        )


def deactivate_product(product_id: int) -> None:
    auth_service.require("editar_producto")
    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            raise CatalogError("El producto ya no existe.")
        product.active = False
        logger.info(f"Producto desactivado: {product.name}")


# ── Códigos alternos (caso Hot Wheels) ───────────────────────────────────


def add_barcode(product_id: int, barcode: str, label: str = "") -> None:
    """Añade otro código de barras al mismo producto."""
    auth_service.require("editar_producto")

    barcode = normalize_barcode(barcode)
    if not barcode:
        raise CatalogError("El código no puede estar vacío.")

    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            raise CatalogError("El producto ya no existe.")

        owner = session.query(Product).filter(Product.barcode == barcode).first()
        if owner is not None:
            if owner.id == product_id:
                raise CatalogError("Ese ya es el código principal de este producto.")
            raise CatalogError(f"El código {barcode} ya es de {owner.name}.")

        alias = (
            session.query(ProductBarcode)
            .filter(ProductBarcode.barcode == barcode)
            .first()
        )
        if alias is not None:
            other = session.get(Product, alias.product_id)
            if alias.product_id == product_id:
                raise CatalogError("Ese código ya está en la lista de este producto.")
            raise CatalogError(
                f"El código {barcode} ya está asignado a {other.name if other else 'otro producto'}."
            )

        session.add(
            ProductBarcode(
                product_id=product_id, barcode=barcode, label=upper(label)
            )
        )
        logger.info(f"Código {barcode} agregado a {product.name}")


def remove_barcode(product_id: int, barcode: str) -> None:
    auth_service.require("editar_producto")
    barcode = normalize_barcode(barcode)
    with session_scope() as session:
        alias = (
            session.query(ProductBarcode)
            .filter(
                ProductBarcode.product_id == product_id,
                ProductBarcode.barcode == barcode,
            )
            .first()
        )
        if alias is None:
            raise CatalogError("Ese código no está en la lista.")
        session.delete(alias)


def list_barcodes(product_id: int) -> list[tuple[str, str, bool]]:
    """(código, etiqueta, es_principal) de todos los códigos del producto."""
    with session_scope() as session:
        product = session.get(Product, product_id)
        if product is None:
            return []
        rows = [(product.barcode, "PRINCIPAL", True)]
        rows += [(b.barcode, b.label or "", False) for b in product.extra_barcodes]
        return rows


# ── Categorías ───────────────────────────────────────────────────────────


def list_categories() -> list[tuple[int, str]]:
    with session_scope() as session:
        rows = session.query(Category).order_by(Category.sort_order, Category.name)
        return [(c.id, c.name) for c in rows]


def get_or_create_category(name: str) -> int:
    """La categoría con ese nombre; si no existe, la crea.

    Para capturar una categoría nueva escribiéndola en el combo, sin pasar por
    otra pantalla. Pide poder dar de alta productos (completo o rápido).
    """
    if not auth_service.can("alta_rapida_producto"):
        auth_service.require("editar_producto")
    name = upper(name)
    if not name:
        raise CatalogError("El nombre de la categoría es obligatorio.")
    with session_scope() as session:
        category = session.query(Category).filter(Category.name == name).first()
        if category is None:
            category = Category(name=name)
            session.add(category)
            session.flush()
            logger.info(f"Categoría creada: {name}")
        return category.id


# ── Estadísticas ─────────────────────────────────────────────────────────


def inventory_stats(rows: list[ProductRow]) -> dict[str, float]:
    return {
        "total": len(rows),
        "low_stock": sum(1 for r in rows if r.is_low_stock),
        "out_of_stock": sum(1 for r in rows if r.stock <= 0),
        "stock_value": sum_pesos(*(line_pesos(r.cost_price, r.stock) for r in rows if r.cost_known)),
        "retail_value": sum_pesos(*(line_pesos(r.sale_price, r.stock) for r in rows)),
        "no_barcode": sum(1 for r in rows if r.code_type == CODE_INTERNAL),
    }


# ── Internos ─────────────────────────────────────────────────────────────


def _normalize(data: dict) -> dict:
    """MAYÚSCULAS en los textos y códigos limpios, en un solo lugar."""
    data = dict(data)
    if "name" in data:
        data["name"] = upper(data["name"])
        data["search_name"] = search_key(data["name"])
    if "description" in data:
        data["description"] = upper(data["description"])
    if "barcode" in data:
        data["barcode"] = normalize_barcode(data["barcode"])
    if "internal_code" in data and data["internal_code"]:
        data["internal_code"] = normalize_barcode(data["internal_code"])
    if "unit" in data:
        data["unit"] = upper(data["unit"])
    return data


def _validate(data: dict) -> None:
    if not data.get("barcode"):
        raise CatalogError(
            "Falta el código. Escanéelo o indique que no tiene código de barras "
            "para asignarle uno interno."
        )
    if not data.get("name"):
        raise CatalogError("El nombre es obligatorio.")
    if data.get("sale_price", 0) <= 0:
        raise CatalogError("El precio de venta debe ser mayor a cero.")
    cost = data.get("cost_price")
    if cost is not None and cost < 0:
        raise CatalogError("El costo no puede ser negativo.")
    if cost is not None and cost > data.get("sale_price", 0):
        raise CatalogError(
            "El costo es mayor que el precio de venta: cada pieza se vendería "
            "con pérdida. Revise los datos."
        )
