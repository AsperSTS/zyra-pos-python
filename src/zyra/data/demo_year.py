"""Un año de operación inventada, para ver la app con datos de verdad.

Con tres ventas de ejemplo todo se ve bien: las gráficas caben, las tablas no
tienen scroll y los insights no dicen nada. Con un año encima salen los
problemas reales — y también se puede juzgar si los números *se entienden*.

Genera, día por día del último año:

- **Ventas** con su hora (dos picos: mañana y salida del trabajo), más los
  viernes y sábados, más en diciembre y el 10 de mayo, y creciendo poco a poco
  a lo largo del año.
- **Compras a proveedor** cuando un producto baja de su mínimo, con subidas de
  costo de vez en cuando (y a veces el precio de venta detrás).
- **Mermas** en lo que se echa a perder.
- **Fiados** de clientes conocidos, con sus abonos; algunos quedan debiendo y
  otros ya liquidaron. Más **créditos a plazos** de artículos caros.
- **Devoluciones** unos días después de la venta, la mayoría con la mercancía
  de regreso al inventario.
- **Gastos** fijos (renta, luz, agua, sueldos) y variables.
- **Cortes de caja** de cada día, casi siempre cuadrados y a veces con un
  faltante chico, que es lo que pasa en la vida real.

Es **determinista**: con la misma semilla salen exactamente los mismos datos,
así una captura de pantalla de ayer se puede comparar con la de hoy.

    zyra --demo-anio            # un año
    zyra --demo-anio --dias 90  # tres meses
"""

from __future__ import annotations

import datetime as _dt
import random
from dataclasses import dataclass, field

from loguru import logger

from zyra.core.money import line_pesos
from zyra.core.text import search_key
from zyra.data.database import get_db
from zyra.data.models import (
    CashMovement,
    CashSession,
    Category,
    Customer,
    Expense,
    Loan,
    LoanInstallment,
    LoanPayment,
    PriceChange,
    Product,
    Refund,
    RefundItem,
    Sale,
    SaleItem,
    StockEntry,
    User,
)
from zyra.data.models.cash import CASH_IN, CASH_OUT, STATUS_CLOSED, STATUS_OPEN
from zyra.data.models.catalog import CODE_BARCODE, CODE_INTERNAL
from zyra.data.models.loans import FREQ_BIWEEKLY, TERM_FIXED, TERM_FLEXIBLE
from zyra.data.models.returns import REFUND_CASH, REFUND_SAME_METHOD
from zyra.data.models.sales import (
    PAYMENT_CARD,
    PAYMENT_CASH,
    PAYMENT_CREDIT,
    PAYMENT_TRANSFER,
)
from zyra.data.models.stock import MOVE_LOSS, MOVE_PURCHASE, PRICE_ALL
from zyra.data.models.users import ROLE_ADMIN, ROLE_CASHIER, ROLE_OWNER

DEFAULT_DAYS = 365
DEFAULT_SEED = 2026

# (código, nombre, venta, costo, mínimo, categoría, peso, perecedero)
# El "peso" es qué tanto se vende: un refresco se lleva veinte veces más que
# un peluche, y sin eso el top de productos sale plano y poco creíble.
CATALOG: tuple[tuple[str, str, float, float, int, str, int, bool], ...] = (
    ("7501055300013", "COCA COLA 600ML", 22.0, 15.0, 24, "BEBIDAS", 100, False),
    ("7501055363513", "AGUA NATURAL 1L", 15.0, 8.5, 24, "BEBIDAS", 85, False),
    ("7501055310012", "COCA COLA 2L", 42.0, 31.0, 12, "BEBIDAS", 45, False),
    ("7501086801015", "JUGO DEL VALLE 1L", 28.0, 19.0, 12, "BEBIDAS", 38, False),
    ("7501234560018", "LECHE ENTERA 1L", 27.0, 21.0, 12, "BEBIDAS", 60, True),
    ("7501030470014", "CAJA DE CHOCOLATES", 120.0, 65.0, 6, "DULCES", 14, False),
    ("7501049300012", "CHICLES TRIDENT", 12.0, 7.0, 20, "DULCES", 70, False),
    ("7501011100017", "PALETAS PAYASO", 16.0, 9.0, 20, "DULCES", 48, False),
    ("7501011113451", "PAPAS SABRITAS", 18.0, 11.0, 24, "SNACKS", 95, False),
    ("7501011122415", "CACAHUATES JAPONESES", 20.0, 12.0, 18, "SNACKS", 52, False),
    ("7501011131417", "GALLETAS EMPERADOR", 19.0, 12.5, 18, "SNACKS", 58, False),
    ("7501125300010", "CUADERNO PROFESIONAL", 45.0, 22.0, 10, "PAPELERÍA", 26, False),
    ("7501125311114", "PLUMAS DE COLORES", 35.0, 18.0, 12, "PAPELERÍA", 30, False),
    ("7501125322218", "CINTA ADHESIVA", 22.0, 11.0, 12, "PAPELERÍA", 25, False),
    ("7501125333312", "HOJAS BLANCAS 100", 60.0, 38.0, 8, "PAPELERÍA", 18, False),
    ("7501777000019", "GLOBO METÁLICO", 30.0, 12.0, 20, "DECORACIÓN", 34, False),
    ("7501777011113", "SERPENTINA", 25.0, 10.0, 15, "DECORACIÓN", 16, False),
    ("7501000910014", "OSO DE PELUCHE CHICO", 150.0, 80.0, 4, "REGALOS", 9, False),
    ("7501234500017", "TAZA DECORADA", 85.0, 40.0, 6, "REGALOS", 15, False),
    ("7501234522216", "MARCO PARA FOTO", 95.0, 52.0, 5, "REGALOS", 11, False),
    ("7501600100013", "DETERGENTE 1KG", 48.0, 33.0, 10, "LIMPIEZA", 40, False),
    ("7501600111117", "CLORO 1L", 26.0, 16.0, 10, "LIMPIEZA", 36, False),
    ("7501600122211", "JABÓN DE BARRA", 14.0, 8.0, 18, "LIMPIEZA", 44, False),
    ("7501600133315", "PAPEL HIGIÉNICO 4", 52.0, 37.0, 12, "LIMPIEZA", 50, False),
    ("7501800100010", "PAN BLANCO GRANDE", 42.0, 31.0, 8, "ABARROTES", 55, True),
    ("7501800111114", "HUEVO KILO", 68.0, 54.0, 10, "ABARROTES", 72, True),
    ("7501800122218", "ARROZ 1KG", 32.0, 23.0, 12, "ABARROTES", 42, False),
    ("7501800133312", "FRIJOL 1KG", 38.0, 28.0, 12, "ABARROTES", 40, False),
    ("7501800144416", "ACEITE 1L", 46.0, 35.0, 10, "ABARROTES", 33, False),
    ("7501800155510", "AZÚCAR 1KG", 30.0, 22.0, 12, "ABARROTES", 35, False),
)

#: Sin código de fábrica: los del código interno de 4 dígitos.
NO_BARCODE: tuple[tuple[str, str, float, float, int, str, int], ...] = (
    ("1042", "COMAL DE BARRO", 180.0, 110.0, 2, "REGALOS", 4),
    ("2318", "ESCOBA DE PLÁSTICO", 75.0, 45.0, 3, "LIMPIEZA", 8),
    ("5507", "CUBETA 10L", 65.0, 38.0, 3, "LIMPIEZA", 7),
    ("3164", "TRAPEADOR", 89.0, 52.0, 3, "LIMPIEZA", 6),
    ("4820", "VELADORA GRANDE", 28.0, 15.0, 10, "DECORACIÓN", 12),
)

MULTI_BARCODE = {
    "7501000910014": [("7501000910021", "SERIE 2024"), ("7501000910038", "SERIE 2025")],
    "7501011113451": [("7501011113468", "BOLSA FAMILIAR")],
}

CUSTOMERS = (
    ("DOÑA MARY", "5512340001"),
    ("CARLOS MECÁNICO", "5512340002"),
    ("LA SEÑORA DEL 12", "5512340003"),
    ("DON JOSÉ", "5512340004"),
    ("MAESTRA LUPITA", "5512340005"),
    ("EL GÜERO DE LA ESQUINA", "5512340006"),
    ("FAMILIA RAMÍREZ", "5512340007"),
    ("DOÑA CHUY", "5512340008"),
    ("JOVEN DEL TALLER", "5512340009"),
    ("SEÑOR PACO", "5512340010"),
)

CREDIT_ITEMS = (
    ("TELÉFONO SAMSUNG A15", 4200.0, 8),
    ("LICUADORA OSTER", 1800.0, 6),
    ("BICICLETA RODADA 26", 3500.0, 10),
    ("PANTALLA 32 PULGADAS", 5200.0, 12),
    ("VENTILADOR DE TORRE", 1200.0, 4),
    ("HORNO DE MICROONDAS", 2600.0, 8),
)

REFUND_REASONS = (
    "No le gustó el color",
    "Venía abierto",
    "Se equivocó de producto",
    "Venía caducado",
    "Compró de más",
)

LOSS_REASONS = ("Se caducó", "Se rompió en el anaquel", "Se echó a perder")

#: Gastos fijos: (día del mes, descripción, monto, categoría). El 0 significa
#: "cada quincena".
FIXED_EXPENSES = (
    (1, "RENTA DEL LOCAL", 3500.0, "Renta"),
    (5, "LUZ", 890.0, "Servicios"),
    (8, "AGUA", 240.0, "Servicios"),
    (10, "INTERNET Y TELÉFONO", 499.0, "Servicios"),
    (0, "SUELDO AYUDANTE", 1800.0, "Empleados"),
)


@dataclass
class _Item:
    """Un producto en memoria: evita ir a la base por cada venta."""

    entity: Product
    weight: int
    minimum: int
    perishable: bool
    stock: float = 0.0
    cost: float = 0.0
    price: float = 0.0
    purchases: list = field(default_factory=list)


def seed_year(days: int = DEFAULT_DAYS, seed: int = DEFAULT_SEED, force: bool = False) -> bool:
    """Siembra `days` días de operación. False si ya había datos."""
    rng = random.Random(seed)
    db = get_db()
    today = _dt.date.today()
    start = today - _dt.timedelta(days=days - 1)

    with db.session() as session:
        if not force and session.query(Sale.id).first() is not None:
            logger.info("La base ya tiene ventas: no se siembra el año demo.")
            return False

        logger.info(f"Sembrando {days} días de operación (semilla {seed})…")
        users = _seed_users(session)
        items = _seed_catalog(session, rng, start)
        customers = _seed_customers(session)
        session.flush()

        state = _Simulation(session, rng, users, items, customers, start, today)
        state.run()
        session.flush()
        logger.info(
            f"Listo: {state.sales_count} ventas, {state.refunds_count} devoluciones, "
            f"{state.purchases_count} compras, {state.loans_count} fiados."
        )
    return True


# ── Catálogo, usuarios y clientes ────────────────────────────────────────


def _seed_users(session) -> dict[str, User]:
    """Dueña y dos cajeros: las ventas quedan firmadas por gente distinta."""
    perfiles = (
        ("ROSA", ROLE_OWNER, "5829", "rosa@ejemplo.com", "tienda2026"),
        ("JUANA", ROLE_CASHIER, "5678", None, None),
        ("LUIS", ROLE_CASHIER, "4682", None, None),
        ("MARISOL", ROLE_ADMIN, "9137", "marisol@ejemplo.com", "gerencia2026"),
    )
    users: dict[str, User] = {}
    for name, role, pin, email, password in perfiles:
        user = session.query(User).filter(User.name == name).first()
        if user is None:
            user = User(name=name, role=role, email=email)
            user.set_pin(pin)
            if password:
                user.set_password(password)
            session.add(user)
        users[name] = user
    session.flush()
    return users


def _seed_catalog(session, rng: random.Random, start: _dt.date) -> list[_Item]:
    categories: dict[str, Category] = {}
    for _c, _n, _p, _co, _m, category, *_rest in CATALOG:
        categories.setdefault(category, Category(name=category))
    for _c, _n, _p, _co, _m, category, _w in NO_BARCODE:
        categories.setdefault(category, Category(name=category))
    session.add_all(categories.values())
    session.flush()

    items: list[_Item] = []
    for code, name, price, cost, minimum, category, weight, perishable in CATALOG:
        stock = max(minimum * 2, int(weight / 4) + minimum)
        product = Product(
            barcode=code,
            code_type=CODE_BARCODE,
            name=name,
            search_name=search_key(name),
            sale_price=price,
            cost_price=cost,
            stock=stock,
            stock_min=minimum,
            category_id=categories[category].id,
            created_at=_dt.datetime.combine(start, _dt.time(8, 0)),
        )
        session.add(product)
        items.append(_Item(product, weight, minimum, perishable, stock, cost, price))

    for code, name, price, cost, minimum, category, weight in NO_BARCODE:
        product = Product(
            barcode=code,
            internal_code=code,
            code_type=CODE_INTERNAL,
            name=name,
            search_name=search_key(name),
            sale_price=price,
            cost_price=cost,
            stock=minimum * 3,
            stock_min=minimum,
            category_id=categories[category].id,
            created_at=_dt.datetime.combine(start, _dt.time(8, 0)),
        )
        session.add(product)
        items.append(_Item(product, weight, minimum, False, minimum * 3, cost, price))

    session.flush()
    from zyra.data.models import ProductBarcode

    by_code = {item.entity.barcode: item for item in items}
    for code, extras in MULTI_BARCODE.items():
        product = by_code[code].entity
        for barcode, note in extras:
            session.add(ProductBarcode(product_id=product.id, barcode=barcode, label=note))
    return items


def _seed_customers(session) -> list[Customer]:
    customers = [Customer(name=name, phone=phone) for name, phone in CUSTOMERS]
    session.add_all(customers)
    session.flush()
    return customers


# ── Simulación ───────────────────────────────────────────────────────────


class _Simulation:
    """Recorre el año día por día. Cada día es una jornada completa."""

    def __init__(self, session, rng, users, items, customers, start, today):
        self.db = session
        self.rng = rng
        self.users = users
        self.cashiers = [users["JUANA"], users["LUIS"], users["ROSA"]]
        self.items = items
        self.customers = customers
        self.start = start
        self.today = today

        self.sales_count = 0
        self.refunds_count = 0
        self.purchases_count = 0
        self.loans_count = 0
        #: Ventas que todavía pueden tener una devolución, por día.
        self._refundable: list[tuple[_dt.date, Sale, list[SaleItem]]] = []
        #: Cuánto se ha devuelto ya de cada renglón: un ticket puede volver dos
        #: veces y no puede devolver más de lo que se llevó.
        self._refunded_qty: dict[int, float] = {}
        self._open_loans: list[Loan] = []

    # ── Ritmo del negocio ────────────────────────────────────────────────

    def _sales_for(self, day: _dt.date) -> int:
        base = {0: 22, 1: 21, 2: 23, 3: 25, 4: 34, 5: 40, 6: 16}[day.weekday()]
        season = 1.0
        if day.month == 12:
            season = 1.45 if day.day > 10 else 1.2
        elif day.month == 1:
            season = 0.85
        elif (day.month, day.day) in ((5, 9), (5, 10), (2, 13), (2, 14)):
            season = 1.6
        elif day.month == 8:  # regreso a clases
            season = 1.15
        # Quincena: el 15 y el último día del mes se vende más.
        if day.day in (15, 16, 30, 31, 1):
            season *= 1.18
        # Crecimiento del negocio a lo largo del año.
        progress = (day - self.start).days / max(1, (self.today - self.start).days)
        trend = 0.88 + 0.28 * progress
        return max(4, int(base * season * trend * self.rng.uniform(0.82, 1.18)))

    def _sale_time(self, day: _dt.date) -> _dt.datetime:
        """Dos picos: antes del mediodía y a la salida del trabajo."""
        if self.rng.random() < 0.45:
            hour = self.rng.choices([8, 9, 10, 11, 12], weights=[1, 3, 4, 4, 3])[0]
        else:
            hour = self.rng.choices([13, 14, 15, 16, 17, 18, 19, 20], weights=[2, 2, 2, 3, 4, 5, 4, 2])[0]
        return _dt.datetime.combine(day, _dt.time(hour, self.rng.randrange(60), self.rng.randrange(60)))

    def _pick_items(self) -> list[_Item]:
        # Ticket chico y frecuente: en una tienda de barrio la mayoría se lleva
        # una o dos cosas. Con tickets de seis renglones el promedio se iba a
        # $180, que es de supermercado, no de la esquina.
        cuantos = self.rng.choices([1, 2, 3, 4, 5], weights=[46, 28, 14, 8, 4])[0]
        disponibles = [item for item in self.items if item.stock > 0]
        if not disponibles:
            return []
        pesos = [item.weight for item in disponibles]
        elegidos: list[_Item] = []
        for _ in range(cuantos):
            item = self.rng.choices(disponibles, weights=pesos)[0]
            if item not in elegidos:
                elegidos.append(item)
        return elegidos

    # ── El día ───────────────────────────────────────────────────────────

    def run(self) -> None:
        day = self.start
        self._seed_fixed_credits()
        while day <= self.today:
            self._one_day(day)
            day += _dt.timedelta(days=1)

    def _one_day(self, day: _dt.date) -> None:
        es_hoy = day == self.today
        cajero = self.rng.choice(self.cashiers)
        session_cash = self._open_register(day, cajero)

        efectivo = 0.0
        for _ in range(self._sales_for(day)):
            venta = self._one_sale(day, cajero)
            if venta is not None and venta.payment_method == PAYMENT_CASH:
                efectivo += venta.total

        entradas, salidas = self._cash_movements(day, session_cash, cajero)
        self._restock(day)
        self._losses(day)
        self._refunds(day)
        self._loan_payments(day)
        self._expenses(day)

        if not es_hoy:
            self._close_register(day, session_cash, cajero, efectivo, entradas, salidas)

    def _one_sale(self, day: _dt.date, cajero: User) -> Sale | None:
        elegidos = self._pick_items()
        if not elegidos:
            return None

        cuando = self._sale_time(day)
        metodo = self.rng.choices(
            [PAYMENT_CASH, PAYMENT_CARD, PAYMENT_TRANSFER, PAYMENT_CREDIT],
            weights=[62, 20, 9, 9],
        )[0]

        venta = Sale(
            date=cuando,
            total=0.0,
            payment=0.0,
            change=0.0,
            payment_method=metodo,
            user_id=cajero.id,
            register=self.rng.choice([1, 1, 1, 2]),
        )
        self.db.add(venta)
        self.db.flush()

        renglones: list[SaleItem] = []
        total = 0.0
        for item in elegidos:
            maximo = min(3 if item.weight > 60 else 2, int(item.stock))
            if maximo < 1:
                continue
            cantidad = self.rng.randint(1, maximo)
            subtotal = line_pesos(item.price, cantidad)
            renglon = SaleItem(
                sale_id=venta.id,
                product_id=item.entity.id,
                quantity=cantidad,
                unit_price=item.price,
                unit_cost=item.cost,
                subtotal=subtotal,
            )
            self.db.add(renglon)
            renglones.append(renglon)
            item.stock -= cantidad
            item.entity.stock = item.stock
            total += subtotal

        if not renglones:
            self.db.delete(venta)
            return None

        venta.total = round(total, 2)
        if metodo == PAYMENT_CASH:
            venta.payment = float(_round_up_bill(venta.total))
            venta.change = round(venta.payment - venta.total, 2)
        else:
            venta.payment = venta.total

        if metodo == PAYMENT_CREDIT:
            cliente = self.rng.choice(self.customers)
            venta.customer_id = cliente.id
            prestamo = Loan(
                customer_id=cliente.id,
                customer_name=cliente.name,
                phone=cliente.phone or "",
                amount=venta.total,
                date_issued=cuando,
                sale_id=venta.id,
                notes=f"Venta #{venta.id}",
                term_type=TERM_FLEXIBLE,
            )
            self.db.add(prestamo)
            self._open_loans.append(prestamo)
            self.loans_count += 1

        self.sales_count += 1
        # Sólo las de los últimos días pueden devolverse: así las devoluciones
        # quedan repartidas en el año y no todas al final.
        self._refundable.append((day, venta, renglones))
        return venta

    # ── Caja ─────────────────────────────────────────────────────────────

    def _open_register(self, day: _dt.date, cajero: User) -> CashSession:
        turno = CashSession(
            status=STATUS_CLOSED if day != self.today else STATUS_OPEN,
            opened_at=_dt.datetime.combine(day, _dt.time(8, self.rng.randrange(20))),
            opened_by_id=cajero.id,
            opened_by_name=cajero.name,
            opening_amount=self.rng.choice([500.0, 600.0, 800.0, 1000.0]),
        )
        self.db.add(turno)
        self.db.flush()
        return turno

    def _cash_movements(self, day: _dt.date, turno: CashSession, cajero: User) -> tuple[float, float]:
        entradas = salidas = 0.0
        if self.rng.random() < 0.35:
            monto = round(self.rng.uniform(150, 1200), 2)
            self.db.add(
                CashMovement(
                    session_id=turno.id,
                    move_type=CASH_OUT,
                    amount=monto,
                    reason=self.rng.choice(
                        ["Pago al repartidor de refrescos", "Pago de pan", "Compra de bolsas", "Pago de garrafones"]
                    ),
                    date=_dt.datetime.combine(day, _dt.time(self.rng.randint(9, 18), self.rng.randrange(60))),
                    user_id=cajero.id,
                    user_name=cajero.name,
                )
            )
            salidas += monto
        if self.rng.random() < 0.15:
            monto = round(self.rng.uniform(200, 800), 2)
            self.db.add(
                CashMovement(
                    session_id=turno.id,
                    move_type=CASH_IN,
                    amount=monto,
                    reason=self.rng.choice(["Cambio de la papelería", "Abono de un fiado", "Dinero para cambio"]),
                    date=_dt.datetime.combine(day, _dt.time(self.rng.randint(9, 18), self.rng.randrange(60))),
                    user_id=cajero.id,
                    user_name=cajero.name,
                )
            )
            entradas += monto
        return entradas, salidas

    def _close_register(
        self, day: _dt.date, turno: CashSession, cajero: User, efectivo: float, entradas: float, salidas: float
    ) -> None:
        esperado = round(turno.opening_amount + efectivo + entradas - salidas, 2)
        # Casi siempre cuadra; a veces falta un poco (cambio mal dado).
        diferencia = 0.0
        tirada = self.rng.random()
        if tirada > 0.86:
            diferencia = -round(self.rng.uniform(5, 90), 2)
        elif tirada > 0.80:
            diferencia = round(self.rng.uniform(5, 40), 2)
        turno.closed_at = _dt.datetime.combine(day, _dt.time(21, self.rng.randrange(40)))
        turno.closed_by_id = cajero.id
        turno.closed_by_name = cajero.name
        turno.expected_amount = esperado
        turno.counted_amount = round(esperado + diferencia, 2)
        turno.status = STATUS_CLOSED

    # ── Inventario ───────────────────────────────────────────────────────

    def _restock(self, day: _dt.date) -> None:
        """Compra lo que bajó del mínimo. Los proveedores no vienen a diario."""
        if day.weekday() in (6,):
            return
        for item in self.items:
            if item.stock > item.minimum:
                continue
            if self.rng.random() < 0.25:  # a veces el proveedor tarda un día
                continue
            cantidad = max(item.minimum * 3, int(item.weight / 2) or 6)
            # El costo sube de vez en cuando; el precio, menos seguido.
            if self.rng.random() < 0.08:
                nuevo_costo = round(item.cost * self.rng.uniform(1.03, 1.12), 2)
                if self.rng.random() < 0.6:
                    nuevo_precio = round(max(item.price, nuevo_costo * 1.35) / 0.5) * 0.5
                    self.db.add(
                        PriceChange(
                            product_id=item.entity.id,
                            user_id=self.users["ROSA"].id,
                            old_sale_price=item.price,
                            new_sale_price=nuevo_precio,
                            old_cost_price=item.cost,
                            new_cost_price=nuevo_costo,
                            strategy=PRICE_ALL,
                            date=_dt.datetime.combine(day, _dt.time(8, 30)),
                        )
                    )
                    item.price = nuevo_precio
                    item.entity.sale_price = nuevo_precio
                item.cost = nuevo_costo
                item.entity.cost_price = nuevo_costo

            antes = item.stock
            item.stock += cantidad
            item.entity.stock = item.stock
            self.db.add(
                StockEntry(
                    product_id=item.entity.id,
                    user_id=self.users["ROSA"].id,
                    move_type=MOVE_PURCHASE,
                    quantity=cantidad,
                    unit_cost=item.cost,
                    stock_before=antes,
                    stock_after=item.stock,
                    date=_dt.datetime.combine(day, _dt.time(8, self.rng.randrange(45))),
                    supplier=self.rng.choice(["ABARROTES DEL CENTRO", "DISTRIBUIDORA LÓPEZ", "PROVEEDOR LOCAL"]),
                )
            )
            self.purchases_count += 1

    def _losses(self, day: _dt.date) -> None:
        perecederos = [item for item in self.items if item.perishable and item.stock > 3]
        if not perecederos or self.rng.random() > 0.12:
            return
        item = self.rng.choice(perecederos)
        cantidad = self.rng.randint(1, 3)
        antes = item.stock
        item.stock -= cantidad
        item.entity.stock = item.stock
        self.db.add(
            StockEntry(
                product_id=item.entity.id,
                user_id=self.users["ROSA"].id,
                move_type=MOVE_LOSS,
                quantity=-cantidad,
                unit_cost=item.cost,
                stock_before=antes,
                stock_after=item.stock,
                date=_dt.datetime.combine(day, _dt.time(20, self.rng.randrange(50))),
                notes=self.rng.choice(LOSS_REASONS),
            )
        )

    # ── Devoluciones ─────────────────────────────────────────────────────

    def _refunds(self, day: _dt.date) -> None:
        """Devoluciones de ventas de los días anteriores (1.5% de los tickets)."""
        candidatas = [(d, v, r) for d, v, r in self._refundable if 0 < (day - d).days <= 6]
        self._refundable = [(d, v, r) for d, v, r in self._refundable if (day - d).days <= 6]
        if not candidatas:
            return
        cuantas = sum(1 for _ in candidatas if self.rng.random() < 0.015)
        for _ in range(cuantas):
            _d, venta, renglones = self.rng.choice(candidatas)
            disponibles = [
                r for r in renglones if r.quantity - self._refunded_qty.get(r.id, 0.0) >= 1
            ]
            if not disponibles:
                continue
            renglon = self.rng.choice(disponibles)
            queda = int(renglon.quantity - self._refunded_qty.get(renglon.id, 0.0))
            cantidad = 1 if queda <= 1 else self.rng.randint(1, queda)
            self._refunded_qty[renglon.id] = self._refunded_qty.get(renglon.id, 0.0) + cantidad
            total = line_pesos(renglon.unit_price, cantidad)
            costo = line_pesos(renglon.unit_cost, cantidad)
            regresa = self.rng.random() < 0.8
            devolucion = Refund(
                date=_dt.datetime.combine(day, _dt.time(self.rng.randint(10, 19), self.rng.randrange(60))),
                sale_id=venta.id,
                total=total,
                cost=costo,
                method=REFUND_CASH if venta.payment_method == PAYMENT_CASH else REFUND_SAME_METHOD,
                reason=self.rng.choice(REFUND_REASONS),
                restocked=regresa,
                user_id=self.users["ROSA"].id,
                user_name="ROSA",
            )
            self.db.add(devolucion)
            self.db.flush()
            self.db.add(
                RefundItem(
                    refund_id=devolucion.id,
                    sale_item_id=renglon.id,
                    product_id=renglon.product_id,
                    quantity=cantidad,
                    unit_price=renglon.unit_price,
                    unit_cost=renglon.unit_cost,
                    subtotal=total,
                )
            )
            if regresa:
                item = next((i for i in self.items if i.entity.id == renglon.product_id), None)
                if item is not None:
                    item.stock += cantidad
                    item.entity.stock = item.stock
            self.refunds_count += 1

    # ── Créditos ─────────────────────────────────────────────────────────

    def _seed_fixed_credits(self) -> None:
        """Artículos caros a plazos, repartidos en el año."""
        for index, (articulo, precio, pagos) in enumerate(CREDIT_ITEMS):
            cliente = self.customers[index % len(self.customers)]
            dias_atras = int((self.today - self.start).days * (0.15 + 0.13 * index))
            emitido = self.today - _dt.timedelta(days=max(20, dias_atras))
            enganche = round(precio * self.rng.choice([0.0, 0.1, 0.15]), 2)
            financiado = round(precio - enganche, 2)
            prestamo = Loan(
                customer_id=cliente.id,
                customer_name=cliente.name,
                phone=cliente.phone or "",
                amount=financiado,
                date_issued=_dt.datetime.combine(emitido, _dt.time(12, 0)),
                notes=articulo,
                item_description=articulo,
                term_type=TERM_FIXED,
                down_payment=enganche,
                installment_count=pagos,
                frequency=FREQ_BIWEEKLY,
            )
            self.db.add(prestamo)
            self.db.flush()

            base = round(financiado / pagos, 2)
            pagados = 0.0
            vencimiento = emitido + _dt.timedelta(days=15)
            proximo = None
            for numero in range(1, pagos + 1):
                monto = base if numero < pagos else round(financiado - base * (pagos - 1), 2)
                vencido = vencimiento <= self.today
                # Casi todos pagan lo vencido; uno se atrasa a propósito.
                paga = vencido and (index != 3 or numero <= 2) and self.rng.random() < 0.92
                cuota = LoanInstallment(
                    loan_id=prestamo.id,
                    number=numero,
                    due_date=_dt.datetime.combine(vencimiento, _dt.time.min),
                    amount=monto,
                    paid_amount=monto if paga else 0.0,
                )
                cuota.refresh_status()
                self.db.add(cuota)
                if paga:
                    pagados += monto
                    self.db.add(
                        LoanPayment(
                            loan_id=prestamo.id,
                            amount=monto,
                            date=_dt.datetime.combine(vencimiento, _dt.time(11, 30)),
                            user_id=self.users["ROSA"].id,
                            user_name="ROSA",
                            notes=f"Pago {numero}",
                        )
                    )
                elif proximo is None:
                    proximo = vencimiento
                vencimiento += _dt.timedelta(days=15)

            prestamo.amount_paid = round(pagados, 2)
            prestamo.is_paid = pagados >= financiado - 0.005
            prestamo.date_paid = _dt.datetime.combine(self.today, _dt.time(12, 0)) if prestamo.is_paid else None
            prestamo.next_due_date = (
                None if prestamo.is_paid or proximo is None else _dt.datetime.combine(proximo, _dt.time.min)
            )
            self.loans_count += 1

    def _loan_payments(self, day: _dt.date) -> None:
        """Abonos a los fiados sueltos: la mayoría paga en la quincena."""
        pendientes = [loan for loan in self._open_loans if not loan.is_paid and loan.date_issued.date() < day]
        for prestamo in pendientes:
            dias = (day - prestamo.date_issued.date()).days
            probabilidad = 0.06 + min(0.3, dias * 0.01)
            if day.day in (15, 16, 30, 31, 1):
                probabilidad *= 2.2
            if self.rng.random() > probabilidad:
                continue
            resta = round(prestamo.amount - (prestamo.amount_paid or 0.0), 2)
            if resta <= 0:
                continue
            monto = resta if self.rng.random() < 0.55 else round(resta * self.rng.uniform(0.3, 0.8), 2)
            monto = min(resta, max(10.0, monto))
            self.db.add(
                LoanPayment(
                    loan_id=prestamo.id,
                    amount=monto,
                    date=_dt.datetime.combine(day, _dt.time(self.rng.randint(9, 20), self.rng.randrange(60))),
                    user_id=self.users["ROSA"].id,
                    user_name="ROSA",
                )
            )
            prestamo.amount_paid = round((prestamo.amount_paid or 0.0) + monto, 2)
            if prestamo.amount_paid >= prestamo.amount - 0.005:
                prestamo.is_paid = True
                prestamo.date_paid = _dt.datetime.combine(day, _dt.time(12, 0))

    # ── Gastos ───────────────────────────────────────────────────────────

    def _expenses(self, day: _dt.date) -> None:
        for dia_mes, descripcion, monto, categoria in FIXED_EXPENSES:
            if dia_mes == 0:
                if day.day not in (15, 30):
                    continue
            elif day.day != dia_mes:
                continue
            variacion = self.rng.uniform(0.92, 1.12) if categoria == "Servicios" else 1.0
            self.db.add(
                Expense(
                    date=_dt.datetime.combine(day, _dt.time(10, 0)),
                    description=descripcion,
                    amount=round(monto * variacion, 2),
                    category=categoria,
                )
            )
        if self.rng.random() < 0.10:
            self.db.add(
                Expense(
                    date=_dt.datetime.combine(day, _dt.time(self.rng.randint(9, 19), 0)),
                    description=self.rng.choice(
                        ["GASOLINA PARA EL REPARTO", "MANTENIMIENTO DEL REFRIGERADOR", "BOLSAS Y ENVOLTURAS",
                         "PINTURA DEL LOCAL", "CAMBIO DE FOCOS"]
                    ),
                    amount=round(self.rng.uniform(120, 900), 2),
                    category=self.rng.choice(["Transporte", "Mantenimiento", "Otro"]),
                )
            )


def _round_up_bill(total: float) -> float:
    """Con qué billete paga alguien un total: el siguiente redondo."""
    for bill in (20, 50, 100, 200, 500, 1000):
        if total <= bill:
            return float(bill)
    return float(int(total / 500 + 1) * 500)
