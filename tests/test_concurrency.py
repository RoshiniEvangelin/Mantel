"""The tests that prove the core promise: one item is sold to exactly one person.

These use real threads and real separate database connections, so requests genuinely overlap.
"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.database.session import SessionLocal
from app.main import app
from app.models.item import Item
from app.models.order import Order, OrderStatus
from app.repositories.order_repository import OrderRepository
from app.services.order_service import order_service

N = 40


def test_many_buyers_reserve_at_once_exactly_one_wins(client, item, make_user):
    buyers = [make_user(f"buyer{i}") for i in range(N)]
    gate = Barrier(N)  # every thread waits here, then all fire at the same instant

    def attempt(headers):
        c = TestClient(app)
        gate.wait()
        return c.post(f"/reservations/{item['id']}", headers=headers).status_code

    with ThreadPoolExecutor(N) as pool:
        codes = list(pool.map(attempt, buyers))
    assert codes.count(201) == 1
    assert codes.count(409) == N - 1


def test_double_clicking_pay_sells_once(client, item, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    gate = Barrier(10)

    def attempt(_):
        c = TestClient(app)
        gate.wait()
        return c.post(f"/orders/{order['id']}/pay", headers=alice).status_code

    with ThreadPoolExecutor(10) as pool:
        codes = list(pool.map(attempt, range(10)))
    assert 500 not in codes
    assert codes.count(200) >= 1
    with SessionLocal() as s:
        paid = s.execute(select(Order).where(Order.item_id == item["id"], Order.status == OrderStatus.PAID)).all()
        assert len(paid) == 1


def test_atomic_sold_flag_only_one_winner(item):
    """Even calling the low-level 'claim' directly from many connections, only one flips sold."""
    repo = OrderRepository()
    gate = Barrier(N)

    def attempt(_):
        with SessionLocal() as s:
            gate.wait()
            won = repo.claim_item_as_sold(s, item["id"])
            s.commit()
            return won

    with ThreadPoolExecutor(N) as pool:
        results = list(pool.map(attempt, range(N)))
    assert results.count(True) == 1


def test_mark_paid_is_safe_to_repeat(client, item, alice):
    client.post(f"/reservations/{item['id']}", headers=alice)
    order = client.post("/orders", json={"item_id": item["id"]}, headers=alice).json()
    gate = Barrier(10)

    def attempt(_):
        with SessionLocal() as s:
            gate.wait()
            return order_service.mark_paid(s, order["id"], payment_intent="pi_test")

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(attempt, range(10)))
    assert all(results)  # first one sells, the rest see "already PAID" and agree
    with SessionLocal() as s:
        assert s.get(Item, item["id"]).sold is True


def test_database_refuses_two_paid_orders_for_one_item(item, alice, bob):
    """The last line of defence: even if app code were wrong, Postgres blocks the double sale."""
    with SessionLocal() as s:
        s.add(Order(buyer_id=alice.id, item_id=item["id"], status=OrderStatus.PAID, amount_cents=1))
        s.commit()
        s.add(Order(buyer_id=bob.id, item_id=item["id"], status=OrderStatus.PAID, amount_cents=1))
        with pytest.raises(IntegrityError):
            s.commit()
