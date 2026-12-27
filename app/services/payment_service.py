"""Payments.

Two providers, picked with PAYMENT_PROVIDER in .env:

  fake    The "Pay" button marks the order paid immediately. For local development and demos.
  stripe  Real Stripe Checkout in TEST MODE (test cards, no real money):
            1. POST /orders/{id}/checkout -> we create a Stripe Checkout Session and return its URL
            2. the buyer pays on Stripe's own page (we never see card numbers)
            3. Stripe calls POST /payments/webhook -> we verify the signature, then mark_paid
          The order is marked PAID ONLY from the verified webhook, never from the browser
          redirect, because anyone can open a "success" URL in their browser.

Edge case handled: if a payment arrives for an item that has already sold (or for an order that
was cancelled meanwhile), we automatically refund it.
"""

from __future__ import annotations

import json
import logging
import time

import stripe
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.order import Order, OrderStatus
from app.repositories.order_repository import OrderRepository
from app.services.order_service import order_service
from app.services.reservation_service import reservation_service

log = logging.getLogger("reservex.payments")
STRIPE_MIN_SESSION_SECONDS = 30 * 60


class PaymentService:

    def __init__(self):
        self.orders = OrderRepository()

    @property
    def provider(self) -> str:
        return settings.PAYMENT_PROVIDER.lower()

    def _stripe(self):
        if not settings.STRIPE_SECRET_KEY:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR,
                                "Stripe is not configured (STRIPE_SECRET_KEY is empty).")
        stripe.api_key = settings.STRIPE_SECRET_KEY
        return stripe

    # ------------------------------------------------------------------ start checkout
    def start_checkout(self, db: Session, order_id: int, buyer_id: int) -> dict:
        order = order_service.get_order_for_buyer(db, order_id, buyer_id)
        if order.status != OrderStatus.PENDING:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Order is {order.status.value}, not payable.")

        hold = reservation_service.get_hold(order.item_id)
        if hold is None or hold.user_id != buyer_id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Your hold on this item expired. Please reserve it again.")

        if self.provider == "fake":
            return {"provider": "fake", "checkout_url": None, "order_id": order.id}
        if self.provider != "stripe":
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"Unknown PAYMENT_PROVIDER {self.provider!r}")

        # Stretch the hold so it outlives the Stripe session: the buyer can't lose the item mid-payment.
        reservation_service.extend(order.item_id, buyer_id, settings.CHECKOUT_HOLD_SECONDS)

        session = self._stripe().checkout.Session.create(
            mode="payment",
            line_items=[{
                "quantity": 1,
                "price_data": {
                    "currency": settings.CURRENCY,
                    "unit_amount": order.amount_cents,
                    "product_data": {"name": order.item.title},
                },
            }],
            client_reference_id=str(order.id),
            metadata={"order_id": str(order.id), "item_id": str(order.item_id)},
            expires_at=int(time.time()) + STRIPE_MIN_SESSION_SECONDS,
            success_url=f"{settings.FRONTEND_URL}/orders?paid={order.id}",
            cancel_url=f"{settings.FRONTEND_URL}/items/{order.item_id}",
            # The same order always maps to the same session, even if the button is clicked twice.
            idempotency_key=f"checkout-order-{order.id}-{int(order.created_at.timestamp())}",
        )
        order.stripe_session_id = session["id"]
        db.commit()
        return {"provider": "stripe", "checkout_url": session["url"], "order_id": order.id}

    # ------------------------------------------------------------------ webhook
    def handle_webhook(self, db: Session, payload: bytes, signature: str | None) -> dict:
        if not settings.STRIPE_WEBHOOK_SECRET:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "STRIPE_WEBHOOK_SECRET is not configured.")
        try:
            # Verifies the signature (and rejects old replayed messages). Raises if it isn't from Stripe.
            stripe.Webhook.construct_event(payload, signature or "", settings.STRIPE_WEBHOOK_SECRET)
        except (ValueError, stripe.SignatureVerificationError):
            # Not from Stripe (or tampered with). Never act on it.
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid webhook signature.")
        # Now that we know it's genuine, read it as plain JSON (simple dicts, easy to work with).
        event = json.loads(payload)

        kind = event["type"]
        session = event["data"]["object"]
        order = self._order_for_session(db, session)
        if order is None:
            log.warning("webhook %s for unknown session %s", kind, session.get("id"))
            return {"received": True, "action": "ignored_unknown_order"}

        if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            if session.get("payment_status") != "paid":
                return {"received": True, "action": "waiting_for_payment"}
            pi = session.get("payment_intent")
            if order_service.mark_paid(db, order.id, payment_intent=pi or "unknown"):
                return {"received": True, "action": "order_paid"}
            return self._refund(db, order.id, pi)

        if kind in ("checkout.session.expired", "checkout.session.async_payment_failed"):
            locked = self.orders.get_for_update(db, order.id)
            if locked and locked.status == OrderStatus.PENDING:
                locked.status = OrderStatus.FAILED
                db.commit()
                reservation_service.release(locked.item_id, locked.buyer_id)
                return {"received": True, "action": "order_failed"}
            db.rollback()
            return {"received": True, "action": "no_change"}

        return {"received": True, "action": "ignored_event_type"}

    def _order_for_session(self, db: Session, session: dict) -> Order | None:
        order = self.orders.get_by_session(db, session.get("id", ""))
        if order is None:
            oid = (session.get("metadata") or {}).get("order_id") or session.get("client_reference_id")
            if oid and str(oid).isdigit():
                order = self.orders.get_by_id(db, int(oid))
        return order

    def _refund(self, db: Session, order_id: int, payment_intent: str | None) -> dict:
        order = self.orders.get_for_update(db, order_id)
        if order is None or order.status in (OrderStatus.REFUNDED, OrderStatus.PAID):
            db.rollback()
            return {"received": True, "action": "no_change"}
        if payment_intent:
            self._stripe().Refund.create(payment_intent=payment_intent,
                                         idempotency_key=f"refund-order-{order_id}")
        order.status = OrderStatus.REFUNDED
        order.stripe_payment_intent = payment_intent
        db.commit()
        log.warning("order %s refunded: item %s was no longer available", order_id, order.item_id)
        return {"received": True, "action": "refunded"}


payment_service = PaymentService()
