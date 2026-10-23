"""Datos demo.

Opt-in: en el monolito esto corría automáticamente en cualquier base vacía, así
que una instalación nueva en una tienda real arrancaba con Coca Colas y peluches
inventados. Ahora sólo se ejecuta si lo piden (`zyra --demo` o
`settings.seed_demo_data`).
"""

from __future__ import annotations

import datetime as _dt
import random

from loguru import logger
from sqlalchemy.orm import Session

from zyra.core.money import line_pesos, sum_pesos
from zyra.core.text import search_key
from zyra.data.database import get_db
from zyra.data.models import (
    Category,
    Customer,
    Expense,
    Loan,
    Product,
    ProductBarcode,
    Sale,
    SaleItem,
)
from zyra.data.models.catalog import CODE_INTERNAL

DEMO_CATEGORIES = [
    "BEBIDAS",
    "SNACKS",
    "REGALOS",
    "PAPELERÍA",
    "DULCES",
    "DECORACIÓN",
    "JUGUETES",
]

# (código, nombre, venta, costo, stock, mínimo, categoría)
DEMO_PRODUCTS = [
    ("7501055300013", "COCA COLA 600ML", 22.0, 15.0, 50, 10, "BEBIDAS"),
    ("7501011113451", "PAPAS SABRITAS", 18.0, 11.0, 30, 10, "SNACKS"),
    ("7501000910014", "OSO DE PELUCHE CHICO", 150.0, 80.0, 10, 3, "REGALOS"),
    ("7501234500017", "TAZA DECORADA", 85.0, 40.0, 15, 5, "REGALOS"),
    ("7501030470014", "CAJA DE CHOCOLATES", 120.0, 65.0, 20, 5, "DULCES"),
    ("7501125300010", "CUADERNO PROFESIONAL", 45.0, 22.0, 25, 8, "PAPELERÍA"),
    ("7501234511112", "PLUMAS DE COLORES", 35.0, 18.0, 40, 10, "PAPELERÍA"),
    ("7501777000019", "GLOBO METÁLICO", 30.0, 12.0, 60, 15, "DECORACIÓN"),
    ("7501055363513", "AGUA NATURAL 1L", 15.0, 8.0, 80, 20, "BEBIDAS"),
    ("7501049300012", "CHICLES TRIDENT", 12.0, 7.0, 3, 10, "DULCES"),
]

# Artículos sin código de fábrica: los que llevan código interno de 4 dígitos.
DEMO_NO_BARCODE = [
    ("1042", "COMAL DE BARRO", 180.0, 110.0, 4, 1, "REGALOS"),
    ("2318", "ESCOBA DE PLÁSTICO", 75.0, 45.0, 6, 2, "REGALOS"),
    ("5507", "CUBETA 10L", 65.0, 38.0, 5, 2, "REGALOS"),
]

#: El caso Hot Wheels: un solo producto, varios códigos de barras.
DEMO_MULTI_BARCODE = {
    "7501000910014": [
        ("7501000910021", "SERIE 2024"),
        ("7501000910038", "SERIE 2025"),
    ]
}


def is_empty(session: Session) -> bool:
    return session.query(Product).count() == 0


def seed_demo_data(days_of_history: int = 21, force: bool = False) -> bool:
    """Siembra catálogo, ventas y usuarios de ejemplo. True si sembró."""
    db = get_db()
    with db.session() as session:
        if not force and not is_empty(session):
            return False

        logger.info("Sembrando datos demo...")
        categories = {name: Category(name=name) for name in DEMO_CATEGORIES}
        session.add_all(categories.values())
        session.flush()

        products = _seed_products(session, categories)
        _seed_extra_barcodes(session, products)
        _seed_sales(session, products, days_of_history)
        _seed_loans(session)
        _seed_expenses(session)

    _seed_users()
    logger.info("Datos demo creados.")
    return True


def _seed_products(session: Session, categories: dict) -> list[Product]:
    products = []

    for barcode, name, sale, cost, stock, minimum, category in DEMO_PRODUCTS:
        products.append(
            Product(
                barcode=barcode,
                name=name,
                search_name=search_key(name),
                sale_price=sale,
                cost_price=cost,
                stock=stock,
                stock_min=minimum,
                category=categories[category],
            )
        )

    for code, name, sale, cost, stock, minimum, category in DEMO_NO_BARCODE:
        products.append(
            Product(
                barcode=code,
                internal_code=code,
                code_type=CODE_INTERNAL,
                name=name,
                search_name=search_key(name),
                sale_price=sale,
                cost_price=cost,
                stock=stock,
                stock_min=minimum,
                category=categories[category],
            )
        )

    session.add_all(products)
    session.flush()
    return products


def _seed_extra_barcodes(session: Session, products: list[Product]) -> None:
    by_barcode = {p.barcode: p for p in products}
    for main_code, aliases in DEMO_MULTI_BARCODE.items():
        product = by_barcode.get(main_code)
        if product is None:
            continue
        for barcode, label in aliases:
            session.add(
                ProductBarcode(product_id=product.id, barcode=barcode, label=label)
            )


def _seed_sales(session: Session, products: list[Product], days: int) -> None:
    for days_ago in range(days, 0, -1):
        date = _dt.datetime.now() - _dt.timedelta(days=days_ago)
        # Sábados y domingos venden más: hace que los insights de "mejor día"
        # tengan algo real que encontrar.
        busy = date.weekday() >= 5
        for _ in range(random.randint(4, 12) if busy else random.randint(1, 5)):
            chosen = random.sample(products, min(random.randint(1, 4), len(products)))
            sale = Sale(
                date=date,
                total=0.0,
                payment_method=random.choice(["efectivo", "efectivo", "tarjeta"]),
                register=random.randint(1, 4),
            )
            session.add(sale)
            session.flush()

            total = 0.0
            for product in chosen:
                quantity = random.randint(1, 3)
                subtotal = line_pesos(product.sale_price, quantity)
                total = sum_pesos(total, subtotal)
                session.add(
                    SaleItem(
                        sale_id=sale.id,
                        product_id=product.id,
                        quantity=quantity,
                        unit_price=product.sale_price,
                        unit_cost=product.cost_price,
                        subtotal=subtotal,
                    )
                )
            sale.total = total
            sale.payment = total


def _seed_loans(session: Session) -> None:
    demo = [
        ("DOÑA MARY", "5512345678", 150.0, 0.0, "Comida del día", 5),
        ("CARLOS MECÁNICO", "", 500.0, 0.0, "Peluche fiado", 45),
        ("LA SEÑORA DEL 12", "", 80.0, 40.0, "Chocolates y refresco", 12),
    ]
    for name, phone, amount, paid, notes, days_ago in demo:
        customer = Customer(name=name, phone=phone)
        session.add(customer)
        session.flush()
        session.add(
            Loan(
                customer_id=customer.id,
                customer_name=name,
                phone=phone,
                amount=amount,
                amount_paid=paid,
                notes=notes,
                date_issued=_dt.datetime.now() - _dt.timedelta(days=days_ago),
            )
        )


def _seed_expenses(session: Session) -> None:
    session.add_all(
        [
            Expense(description="RENTA DEL LOCAL", amount=3500.0, category="Renta"),
            Expense(
                description="RESURTIDO DE MERCANCÍA", amount=1200.0, category="Compras"
            ),
            Expense(description="LUZ Y AGUA", amount=350.0, category="Servicios"),
        ]
    )


def _seed_users() -> None:
    """Un administrador y un cajero, para probar los permisos."""
    from zyra.data.models.users import ROLE_CASHIER, User

    db = get_db()
    with db.session() as session:
        if session.query(User).filter(User.name == "JUANA").first():
            return
        cashier = User(name="JUANA", role=ROLE_CASHIER)
        cashier.set_pin("5678")
        session.add(cashier)
    logger.info("Usuario demo: JUANA / 5678 (cajero)")
