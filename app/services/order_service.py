"""Orders: the path from "I have it on hold" to "I own it".

Lifecycle:
    reserve (Redis hold)  ->  create_order (PENDING)  ->  pay  ->  PAID, item sold
                                       |-> cancel_order -> CANCELLED
                                       |-> hold lost to someone else -> CANCELLED
                                       |-> Stripe session expired -> FAILED
                                       |-> paid but item already sold -> REFUNDED

Every path that sells an item goes through `mark_paid`, so there is exactly one place where
"sold" can happen, and it is protected three ways:
  1. the buyer must still hold the item (Redis), for the simulated payment,
  2. the atomic `UPDATE ... WHERE sold = false` (only one payment can flip it),
  3. a unique index in Postgres: at most one PAID order per item.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.item import Item
from app.models.order import Order, OrderStatus
from app.models.user import User
from app.repositories.order_repository import OrderRepository
from app.services.reservation_service import reservation_service

log = logging.getLogger("reservex.orders")


class OrderService:

    def __init__(self):
        self.orders = OrderRepository()

    # ------------------------------------------------------------------ create
    def create_order(self, db: Session, item_id: int, buyer: User) -> Order:
        item = db.get(Item, item_id)
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found.")
        if item.sold:
            raise HTTPException(status.HTTP_409_CONFLICT, "Item has already been sold.")
        if item.seller_id == buyer.id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "You can't buy your own item.")

        hold = reservation_service.get_hold(item_id)
        if hold is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Reserve the item before ordering it.")
        if hold.user_id != buyer.id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Someone else has this item on hold.")

        for old in self.orders.get_pending_for_item(db, item_id):
            if old.buyer_id == buyer.id:
                return self.orders.get_by_id(db, old.id)  # clicking "order" twice returns the same order
            # This person's hold is gone (we hold it now), so their unpaid order is dead.
            old.status = OrderStatus.CANCELLED
            log.info("order %s cancelled: buyer %s lost the hold on item %s", old.id, old.buyer_id, item_id)

        order = Order(buyer_id=buyer.id, item_id=item_id, status=OrderStatus.PENDING,
                      amount_cents=item.price_cents)
        db.add(order)
        try:
            db.commit()
        except IntegrityError:
            # Another request created a pending order for this item at the same moment.
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, "An order for this item is already in progress.")
        return self.orders.get_by_id(db, order.id)

    # ------------------------------------------------------------------ read
    def get_orders(self, db: Session, buyer_id: int) -> list[Order]:
        return self.orders.get_by_buyer(db, buyer_id)

    def get_order_for_buyer(self, db: Session, order_id: int, buyer_id: int) -> Order:
        order = self.orders.get_by_id(db, order_id)
        if order is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found.")
        if order.buyer_id != buyer_id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this order.")
        return order

    def get_seller_orders(self, db: Session, seller_id: int) -> list[Order]:
        return self.orders.get_by_seller(db, seller_id)

    # ------------------------------------------------------------------ pay (simulated)
    def pay_order(self, db: Session, order_id: int, buyer_id: int) -> Order:
        """The simulated 'Pay' button (PAYMENT_PROVIDER=fake). Real money goes through Stripe."""
        order = self.get_order_for_buyer(db, order_id, buyer_id)
        if order.status != OrderStatus.PENDING:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Only pending orders can be paid (this one is {order.status.value}).")
        hold = reservation_service.get_hold(order.item_id)
        if hold is None or hold.user_id != buyer_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Your hold on this item expired. Please reserve it again.")

        if not self.mark_paid(db, order.id):
            raise HTTPException(status.HTTP_409_CONFLICT, "Item has already been sold.")
        return self.orders.get_by_id(db, order.id)

    # ------------------------------------------------------------------ the one place items get sold
    def mark_paid(self, db: Session, order_id: int, payment_intent: str | None = None) -> bool:
        """Try to turn a PENDING order into PAID and the item into sold, atomically.

        Returns True if this order won the item, False if the item was already sold
        (the caller decides what to do then: show an error, or refund a real payment).
        Safe to call twice for the same order: the second call just returns True.
        """
        order = self.orders.get_for_update(db, order_id)  # row lock: one payer at a time per order
        if order is None:
            db.rollback()
            return False
        if order.status == OrderStatus.PAID:
            db.rollback()
            return True  # already done (e.g. Stripe re-sent the same event)
        if order.status != OrderStatus.PENDING:
            # Cancelled or failed orders never become sales, even if money arrives late.
            # (For Stripe, the payment service refunds that money.)
            db.rollback()
            return False

        if not self.orders.claim_item_as_sold(db, order.item_id):
            db.rollback()
            return False

        order.status = OrderStatus.PAID
        order.paid_at = datetime.now(UTC)
        if payment_intent:
            order.stripe_payment_intent = payment_intent
        # Any other order still waiting on this item can never succeed now.
        for other in self.orders.get_pending_for_item(db, order.item_id):
            if other.id != order.id:
                other.status = OrderStatus.CANCELLED
        try:
            db.commit()
        except IntegrityError:
            # The unique index caught a second PAID order: the database is the final referee.
            db.rollback()
            log.error("unique index blocked a double sale of item %s (order %s)", order.item_id, order_id)
            return False

        reservation_service.release(order.item_id, order.buyer_id)
        log.info("order %s PAID, item %s sold to user %s", order.id, order.item_id, order.buyer_id)
        return True

    # ------------------------------------------------------------------ cancel
    def cancel_order(self, db: Session, order_id: int, buyer_id: int) -> Order:
        order = self.get_order_for_buyer(db, order_id, buyer_id)
        if order.status != OrderStatus.PENDING:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Only pending orders can be cancelled (this one is {order.status.value}).")
        order.status = OrderStatus.CANCELLED
        db.commit()
        reservation_service.release(order.item_id, buyer_id)
        return self.orders.get_by_id(db, order.id)


order_service = OrderService()
