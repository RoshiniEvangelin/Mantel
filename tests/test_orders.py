import time

from app.core.config import settings
from app.core.redis import redis_client
from app.services.reservation_service import hold_key


def test_full_purchase(client, item, alice, buy):
    order = buy(alice, item["id"])
    assert order["status"] == "PAID" and order["paid_at"] is not None
    assert order["amount_cents"] == item["price_cents"]
    assert client.get(f"/items/{item['id']}").json()["sold"] is True
    assert client.get(f"/reservations/{item['id']}").json()["on_hold"] is False  # hold released
    assert [o["status"] for o in client.get("/orders", headers=alice).json()] == ["PAID"]


def test_order_requires_your_own_hold(client, item, seller, alice, bob):
    assert client.post("/orders", json={"item_id": item["id"]}, headers=alice).status_code == 409  # no hold
    client.post(f"/reservations/{item['id']}", headers=alice)
    assert client.post("/orders", json={"item_id": item["id"]}, headers=bob).status_code == 409    # alice's hold
    assert client.post("/orders", json={"item_id": item["id"]}, headers=seller).status_code == 400  # own item
    assert client.post("/orders", json={"item_id": 99999}, headers=alice).status_code == 404


def test_ordering_twice_returns_same_order(client, item, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    a = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    b = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    assert a["id"] == b["id"]


def test_price_is_locked_when_order_is_created(client, item, seller, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    assert order["amount_cents"] == 150000


def test_pay_fails_if_hold_expired(client, item, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    redis_client.delete(hold_key(item["id"]))  # simulate the 15 minutes running out
    r = client.post(f"/orders/{order['id']}/pay", headers=alice)
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert client.get(f"/items/{item['id']}").json()["sold"] is False


def test_expired_buyer_is_replaced_and_cannot_pay(client, item, alice, bob):
    """Alice's hold runs out, Bob takes over. Alice's old order is cancelled; only Bob can buy."""
    settings.RESERVATION_TTL = 1
    client.post(f"/reservations/{item['id']}", headers=alice)
    alice_order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    time.sleep(1.6)
    settings.RESERVATION_TTL = 900

    client.post(f"/reservations/{item['id']}", headers=bob)
    bob_order = client.post("/orders", json={"item_id": item["id"]}, headers=bob).json()
    assert client.get(f"/orders/{alice_order['id']}", headers=alice).json()["status"] == "CANCELLED"

    assert client.post(f"/orders/{alice_order['id']}/pay", headers=alice).status_code == 409
    assert client.post(f"/orders/{bob_order['id']}/pay", headers=bob).json()["status"] == "PAID"


def test_paying_twice_is_rejected(client, item, alice, buy):
    order = buy(alice, item["id"])
    r = client.post(f"/orders/{order['id']}/pay", headers=alice)
    assert r.status_code == 409 and "PAID" in r.json()["detail"]


def test_cancel_order(client, item, alice, bob):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    assert client.post(f"/orders/{order['id']}/cancel", headers=bob).status_code == 403
    r = client.post(f"/orders/{order['id']}/cancel", headers=alice)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    assert client.get(f"/reservations/{item['id']}").json()["on_hold"] is False  # hold released too
    assert client.post(f"/orders/{order['id']}/cancel", headers=alice).status_code == 409
    assert client.post(f"/orders/{order['id']}/pay", headers=alice).status_code == 409


def test_orders_are_private(client, item, alice, bob):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    assert client.get(f"/orders/{order['id']}", headers=bob).status_code == 403
    assert client.post(f"/orders/{order['id']}/pay", headers=bob).status_code == 403
    assert client.get("/orders", headers=bob).json() == []
    assert client.get("/orders/99999", headers=alice).status_code == 404


def test_pay_endpoint_disabled_when_stripe_is_on(client, item, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    settings.PAYMENT_PROVIDER = "stripe"
    assert client.post(f"/orders/{order['id']}/pay", headers=alice).status_code == 400
