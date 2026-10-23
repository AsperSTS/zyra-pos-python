"""Entradas de mercancía y cambios de precio.

El problema que resuelve la parte de precios: llega mercancía más cara y el
dueño tiene que decidir qué hacer con lo que ya está en el estante comprado
más barato. Las tres respuestas razonables están en `PRICE_STRATEGY_LABELS`:

- **Mantener** el precio (se absorbe el aumento).
- **Todo el stock**, desde ya (lo viejo se vende al precio nuevo — más margen
  en esas piezas).
- **Sólo lo nuevo**: se respeta el precio viejo hasta agotar lo que había, y
  entonces sube solo.

La tercera es la que la gente pide y ningún POS chico implementa. Aquí se hace
con un umbral, no con lotes FIFO: se guarda el precio futuro y el nivel de
stock al que entra en vigor. Cuando las ventas bajan el stock a ese número, el
precio cambia automáticamente. Es aproximado (no rastrea qué pieza física es de
qué compra) pero es exacto para lo que importa: no cobrarle de más al cliente
por la mercancía vieja.
"""

from __future__ import annotations

import datetime as _dt
import math
from contextlib import nullcontext
from dataclasses import dataclass

from loguru import logger
from sqlalchemy.orm import Session, joinedload

from zyra.core.serialization import Serializable
from zyra.core.text import clean, upper
from zyra.data.database import session_scope
from zyra.data.models import PriceChange, Product, StockEntry
from zyra.data.models.stock import (
    MOVE_ADJUST,
    MOVE_LABELS,
    MOVE_LOSS,
    MOVE_REASONS,
    MOVE_RETURN,
    REASON_LABELS,
    MOVE_PURCHASE,
    PRICE_ALL,
    PRICE_KEEP,
    PRICE_NEW_ONLY,
)
from zyra.services import auth_service


class StockError(Exception):
    """Error de negocio al mover inventario."""


@dataclass(frozen=True)
class StockEntryRow(Serializable):
    id: int
    product_id: int
    product_name: str
    move_type: str
    move_label: str
    quantity: float
    unit_cost: float
    stock_before: float
    stock_after: float
    date: _dt.datetime
    user_name: str
    supplier: str
    notes: str
    reason: str = ""

    @property
    def reason_label(self) -> str:
        return REASON_LABELS.get(self.reason, self.reason or "—")

    @property
    def total_cost(self) -> float:
        return self.quantity * self.unit_cost


@dataclass(frozen=True)
class PriceChangeRow(Serializable):
    id: int
    product_id: int
    product_name: str
    old_sale_price: float
    new_sale_price: float
    strategy: str
    date: _dt.datetime
    user_name: str
    automatic: bool

    @property
    def change_pct(self) -> float:
        if not self.old_sale_price:
            return 0.0
        return (self.new_sale_price - self.old_sale_price) / self.old_sale_price * 100


# ── Entradas de mercancía ────────────────────────────────────────────────


def register_entry(
    product_id: int,
    quantity: float,
    unit_cost: float | None = None,
    move_type: str = MOVE_PURCHASE,
    price_strategy: str = PRICE_KEEP,
    new_sale_price: float | None = None,
    supplier: str = "",
    invoice: str = "",
    notes: str = "",
    reason: str | None = None,
) -> StockEntryRow:
    """Registra una entrada (o salida, con cantidad negativa) de inventario.

    Requiere permiso `entrada_stock`: es exactamente la operación que un
    empleado no debe poder hacer.
    """
    session_user = auth_service.require("entrada_stock")

    if not math.isfinite(quantity) or quantity == 0:
        raise StockError("La cantidad debe ser un número válido distinto de cero.")
    if unit_cost is not None and (not math.isfinite(unit_cost) or unit_cost < 0):
        raise StockError("El costo debe ser un número válido mayor o igual a cero.")
    if move_type not in MOVE_LABELS:
        raise StockError("El tipo de movimiento no está reconocido.")
    # Una sola convención de signo: compra y devolución SUMAN, merma RESTA, ajuste va con el signo de la diferencia.
    if move_type in (MOVE_PURCHASE, MOVE_RETURN) and quantity < 0:
        raise StockError("Una compra o una devolución no puede tener cantidad negativa.")
    if move_type == MOVE_LOSS and quantity > 0:
        quantity = -quantity  # una merma siempre resta
    allowed = MOVE_REASONS[move_type]
    reason = allowed[0] if reason is None else reason
    if reason not in allowed:
        raise StockError("El motivo no corresponde a este tipo de movimiento.")

    if price_strategy != PRICE_KEEP:
        auth_service.require("cambiar_precio")
        if new_sale_price is None or not math.isfinite(new_sale_price) or new_sale_price <= 0:
            raise StockError("Falta el precio de venta nuevo.")

    with session_scope(write=True) as db:
        product = db.get(Product, product_id)
        if product is None:
            raise StockError("El producto ya no existe.")

        before = product.stock or 0.0
        after = before + quantity
        if after < 0:
            raise StockError(
                f"No es posible descontar {abs(quantity):g}: sólo hay {before:g} en existencia."
            )

        cost = unit_cost if unit_cost is not None else product.cost_price  # None = costo desconocido

        entry = StockEntry(
            product_id=product_id,
            user_id=session_user.user_id,
            move_type=move_type,
            quantity=quantity,
            unit_cost=cost,
            stock_before=before,
            stock_after=after,
            supplier=upper(supplier),
            invoice=upper(invoice),
            notes=clean(notes),
            reason=reason,
        )
        db.add(entry)

        product.stock = after
        _apply_price_strategy(
            db, product, price_strategy, new_sale_price, cost, before, session_user
        )

        db.flush()
        row = _entry_row(entry, product.name, session_user.name)

    from zyra.data.models.audit import AUDIT_STOCK_ADJUST, AUDIT_STOCK_ENTRY
    from zyra.services import audit_service

    audit_service.record(
        AUDIT_STOCK_ADJUST if move_type == MOVE_ADJUST else AUDIT_STOCK_ENTRY,
        f"{row.move_label}: {row.product_name} {row.stock_before:g} → "
        f"{row.stock_after:g} ({quantity:+g})",
        target_type="producto", target_id=product_id,
    )
    logger.info(
        f"{row.move_label}: {row.product_name} "
        f"{row.stock_before:g} → {row.stock_after:g} (por {session_user.name})"
    )
    return row


def _apply_price_strategy(
    db, product: Product, strategy: str, new_price: float | None, new_cost: float,
    stock_before: float, session_user
) -> None:
    """Traduce la decisión del usuario a los campos del producto."""
    if strategy == PRICE_KEEP:
        # El costo sí se actualiza aunque el precio no: si no, el margen que
        # reporta la app sería el de la compra anterior.
        if new_cost:
            product.cost_price = new_cost
        return

    old_price = product.sale_price or 0.0
    old_cost = product.cost_price or 0.0

    if strategy == PRICE_ALL:
        product.sale_price = new_price
        product.cost_price = new_cost or old_cost
        product.next_sale_price = None
        product.next_cost_price = None
        product.next_price_at_stock = None
        automatic = 0

    elif strategy == PRICE_NEW_ONLY:
        # El precio viejo sigue vigente mientras quede algo del stock anterior.
        product.next_sale_price = new_price
        product.next_cost_price = new_cost or old_cost
        product.next_price_at_stock = stock_before
        automatic = 0
        logger.info(
            f"{product.name}: {new_price:.2f} entrará en vigor cuando el stock "
            f"baje a {stock_before:g}"
        )
    else:
        raise StockError(f"Estrategia de precio desconocida: {strategy}")

    db.add(
        PriceChange(
            product_id=product.id,
            user_id=session_user.user_id,
            old_sale_price=old_price,
            new_sale_price=new_price,
            old_cost_price=old_cost,
            new_cost_price=new_cost or old_cost,
            strategy=strategy,
            applied_automatically=automatic,
        )
    )


def apply_pending_price_changes(db: Session | None = None) -> int:
    """Activa los precios que estaban esperando a que se agotara el stock viejo.

    Durante una venta reutiliza su sesión: el precio y la venta se confirman
    juntos. Fuera de ella abre una transacción propia.
    """
    changed = 0
    scope = session_scope() if db is None else nullcontext(db)
    with scope as db:
        pending = (
            db.query(Product)
            .filter(
                Product.next_sale_price.isnot(None),
                Product.next_price_at_stock.isnot(None),
            )
            .all()
        )
        for product in pending:
            if (product.stock or 0) > (product.next_price_at_stock or 0):
                continue

            old_price = product.sale_price
            db.add(
                PriceChange(
                    product_id=product.id,
                    old_sale_price=old_price,
                    new_sale_price=product.next_sale_price,
                    old_cost_price=product.cost_price,
                    new_cost_price=product.next_cost_price or product.cost_price,
                    strategy=PRICE_NEW_ONLY,
                    applied_automatically=1,
                    reason="Se agotó el stock al precio anterior",
                )
            )
            product.sale_price = product.next_sale_price
            if product.next_cost_price:
                product.cost_price = product.next_cost_price
            product.next_sale_price = None
            product.next_cost_price = None
            product.next_price_at_stock = None
            changed += 1
            logger.info(
                f"{product.name}: precio actualizado a {product.sale_price:.2f} "
                "(se agotó el stock anterior)"
            )
    return changed


def change_price(
    product_id: int,
    new_sale_price: float,
    strategy: str = PRICE_ALL,
    new_cost_price: float | None = None,
    reason: str = "",
) -> None:
    """Cambio de precio sin entrada de mercancía de por medio."""
    session_user = auth_service.require("cambiar_precio")
    if new_sale_price <= 0:
        raise StockError("El precio debe ser mayor a cero.")

    with session_scope() as db:
        product = db.get(Product, product_id)
        if product is None:
            raise StockError("El producto ya no existe.")

        cost = new_cost_price if new_cost_price is not None else product.cost_price
        _apply_price_strategy(
            db, product, strategy, new_sale_price, cost, product.stock or 0.0,
            session_user,
        )
        if reason:
            change = (
                db.query(PriceChange)
                .filter(PriceChange.product_id == product_id)
                .order_by(PriceChange.id.desc())
                .first()
            )
            if change:
                change.reason = clean(reason)


def cancel_pending_price(product_id: int) -> None:
    auth_service.require("cambiar_precio")
    with session_scope() as db:
        product = db.get(Product, product_id)
        if product is None:
            raise StockError("El producto ya no existe.")
        product.next_sale_price = None
        product.next_cost_price = None
        product.next_price_at_stock = None


def adjust_stock(product_id: int, counted: float, notes: str = "", reason: str | None = None) -> StockEntryRow:
    """Ajuste por conteo físico: se indica lo que hay, no la diferencia."""
    auth_service.require("entrada_stock")
    with session_scope() as db:
        product = db.get(Product, product_id)
        if product is None:
            raise StockError("El producto ya no existe.")
        difference = counted - (product.stock or 0.0)

    if difference == 0:
        raise StockError("El conteo coincide con el sistema: no hay nada que ajustar.")

    return register_entry(
        product_id,
        difference,
        move_type=MOVE_ADJUST,
        notes=notes or f"Conteo físico: {counted:g}",
        reason=reason,
    )


# ── Consultas ────────────────────────────────────────────────────────────


def entry_history(product_id: int | None = None, limit: int = 100) -> list[StockEntryRow]:
    with session_scope() as db:
        query = db.query(StockEntry).options(
            joinedload(StockEntry.product), joinedload(StockEntry.user)
        )
        if product_id is not None:
            query = query.filter(StockEntry.product_id == product_id)
        entries = query.order_by(StockEntry.date.desc()).limit(limit).all()
        return [
            _entry_row(
                entry,
                entry.product.name if entry.product else "—",
                entry.user.name if entry.user else "—",
            )
            for entry in entries
        ]


def price_history(product_id: int | None = None, limit: int = 100) -> list[PriceChangeRow]:
    with session_scope() as db:
        query = db.query(PriceChange).options(
            joinedload(PriceChange.product), joinedload(PriceChange.user)
        )
        if product_id is not None:
            query = query.filter(PriceChange.product_id == product_id)
        changes = query.order_by(PriceChange.date.desc()).limit(limit).all()
        return [
            PriceChangeRow(
                id=c.id,
                product_id=c.product_id,
                product_name=c.product.name if c.product else "—",
                old_sale_price=c.old_sale_price or 0.0,
                new_sale_price=c.new_sale_price or 0.0,
                strategy=c.strategy,
                date=c.date,
                user_name=c.user.name if c.user else "SISTEMA",
                automatic=bool(c.applied_automatically),
            )
            for c in changes
        ]


def pending_price_changes() -> list[tuple[int, str, float, float, float]]:
    """(id, nombre, precio actual, precio futuro, stock al que entra)."""
    with session_scope() as db:
        rows = (
            db.query(Product)
            .filter(Product.next_sale_price.isnot(None))
            .order_by(Product.name)
            .all()
        )
        return [
            (p.id, p.name, p.sale_price, p.next_sale_price, p.next_price_at_stock or 0)
            for p in rows
        ]


def _entry_row(entry: StockEntry, product_name: str, user_name: str) -> StockEntryRow:
    return StockEntryRow(
        id=entry.id,
        product_id=entry.product_id,
        product_name=product_name,
        move_type=entry.move_type,
        move_label=MOVE_LABELS.get(entry.move_type, entry.move_type),
        quantity=entry.quantity,
        unit_cost=entry.unit_cost or 0.0,
        stock_before=entry.stock_before or 0.0,
        stock_after=entry.stock_after or 0.0,
        date=entry.date or _dt.datetime.now(),
        user_name=user_name,
        supplier=entry.supplier or "",
        notes=entry.notes or "",
        reason=entry.reason or "",
    )
