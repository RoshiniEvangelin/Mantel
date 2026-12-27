"""Stripe flow, tested without calling Stripe: we fake the session creation and build webhook
events signed exactly the way Stripe signs them, so the real signature check runs."""

import hashlib
import hmac
import json
import time

import pytest
import stripe

from app.core.config import settings
from app.core.redis import redis_client
from app.services.reservation_service import hold_key

SECRET = "whsec_test_secret"


@pytest.fixture
def stripe_mode(monkeypatch):
    monkeypatch.setattr(settings, "PAYMENT_PROVIDER", "stripe")
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", SECRET)
    calls = {"sessions": [], "refunds": []}

    def fake_session_create(**kw):
        calls["sessions"].append(kw)
        n = len(calls["sessions"])
        return {"id": f"cs_test_{n}", "url": f"https://checkout.stripe.com/c/pay/cs_test_{n}"}

    monkeypatch.setattr(stripe.checkout.Session, "create", staticmethod(fake_session_create))
    monkeypatch.setattr(stripe.Refund, "create", staticmethod(lambda **kw: calls["refunds"].append(kw)))
    return calls


def signed(event: dict, secret: str = SECRET) -> tuple[bytes, str]:
    payload = json.dumps(event).encode()
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return payload, f"t={ts},v1={sig}"


def event(kind: str, session_id: str, order_id: int, paid=True, pi="pi_test_1"):
    return {"id": f"evt_{kind}_{session_id}", "object": "event", "type": kind,
            "data": {"object": {"id": session_id, "object": "checkout.session",
                                "payment_status": "paid" if paid else "unpaid", "payment_intent": pi,
                                "metadata": {"order_id": str(order_id)}, "client_reference_id": str(order_id)}}}


def post_webhook(client, ev, secret=SECRET):
    payload, header = signed(ev, secret)
    return client.post("/payments/webhook", content=payload,
                       headers={"stripe-signature": header, "content-type": "application/json"})


def pending_order(client, item, user):
    client.post(f"/reservations/{item['id']}", headers=user)
    return client.post("/orders", json={"item_id": item["id"]}, headers=user).json()


def test_checkout_creates_session_and_stretches_hold(client, item, alice, stripe_mode):
    order = pending_order(client, item, alice)
    r = client.post(f"/orders/{order['id']}/checkout", headers=alice).json()
    assert r["provider"] == "stripe" and r["checkout_url"].startswith("https://checkout.stripe.com")
    sent = stripe_mode["sessions"][0]
    assert sent["line_items"][0]["price_data"]["unit_amount"] == 150000
    assert sent["metadata"]["order_id"] == str(order["id"])
    assert redis_client.ttl(hold_key(item["id"])) > 30 * 60  # outlives the Stripe session


def test_webhook_marks_paid(client, item, alice, stripe_mode):
    order = pending_order(client, item, alice)
    client.post(f"/orders/{order['id']}/checkout", headers=alice)
    r = post_webhook(client, event("checkout.session.completed", "cs_test_1", order["id"]))
    assert r.status_code == 200 and r.json()["action"] == "order_paid"
    assert client.get(f"/orders/{order['id']}", headers=alice).json()["status"] == "PAID"
    assert client.get(f"/items/{item['id']}").json()["sold"] is True

    # Stripe retries webhooks; a repeat must not break anything
    r = post_webhook(client, event("checkout.session.completed", "cs_test_1", order["id"]))
    assert r.status_code == 200 and r.json()["action"] == "order_paid"
    assert stripe_mode["refunds"] == []


def test_forged_webhook_rejected(client, item, alice, stripe_mode):
    order = pending_order(client, item, alice)
    client.post(f"/orders/{order['id']}/checkout", headers=alice)
    r = post_webhook(client, event("checkout.session.completed", "cs_test_1", order["id"]), secret="whsec_wrong")
    assert r.status_code == 400
    r = client.post("/payments/webhook", content=b"{}", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert client.get(f"/orders/{order['id']}", headers=alice).json()["status"] == "PENDING"


def test_unpaid_completion_does_nothing(client, item, alice, stripe_mode):
    order = pending_order(client, item, alice)
    client.post(f"/orders/{order['id']}/checkout", headers=alice)
    r = post_webhook(client, event("checkout.session.completed", "cs_test_1", order["id"], paid=False))
    assert r.json()["action"] == "waiting_for_payment"
    assert client.get(f"/orders/{order['id']}", headers=alice).json()["status"] == "PENDING"


def test_late_payment_on_cancelled_order_is_refunded(client, item, alice, stripe_mode):
    order = pending_order(client, item, alice)
    client.post(f"/orders/{order['id']}/checkout", headers=alice)
    client.post(f"/orders/{order['id']}/cancel", headers=alice)  # cancels, but the Stripe tab is still open...
    r = post_webhook(client, event("checkout.session.completed", "cs_test_1", order["id"], pi="pi_late"))
    assert r.json()["action"] == "refunded"
    assert stripe_mode["refunds"][0]["payment_intent"] == "pi_late"
    assert client.get(f"/orders/{order['id']}", headers=alice).json()["status"] == "REFUNDED"
    assert client.get(f"/items/{item['id']}").json()["sold"] is False


def test_expired_session_fails_order_and_frees_item(client, item, alice, bob, stripe_mode):
    order = pending_order(client, item, alice)
    client.post(f"/orders/{order['id']}/checkout", headers=alice)
    r = post_webhook(client, event("checkout.session.expired", "cs_test_1", order["id"], paid=False))
    assert r.json()["action"] == "order_failed"
    assert client.get(f"/orders/{order['id']}", headers=alice).json()["status"] == "FAILED"
    assert client.post(f"/reservations/{item['id']}", headers=bob).status_code == 201


def test_payment_config_endpoint(client, stripe_mode):
    assert client.get("/payments/config").json() == {"provider": "stripe"}
