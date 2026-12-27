"""Test setup: a separate Postgres database and Redis database, wiped between tests.

Needs Postgres and Redis running (`docker compose up -d postgres redis` from the project root).
Override with TEST_DATABASE_URL / TEST_REDIS_URL if yours differ.
"""

import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:password@localhost:5432/reservex_test")
os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15")
os.environ["JWT_SECRET_KEY"] = "test-secret"
os.environ["PAYMENT_PROVIDER"] = "fake"
os.environ["LOG_LEVEL"] = "WARNING"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.redis import redis_client  # noqa: E402
from app.database.base import Base  # noqa: E402
from app.database.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app import models as _models  # noqa: E402,F401  (registers all tables)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TYPE IF EXISTS orderstatus"))
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def _clean():
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE orders, items, users RESTART IDENTITY CASCADE"))
    redis_client.flushdb()
    original = (settings.RESERVATION_TTL, settings.PAYMENT_PROVIDER)
    yield
    settings.RESERVATION_TTL, settings.PAYMENT_PROVIDER = original


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


def _register(client, name, seller=False):
    r = client.post("/auth/register", json={"username": name, "email": f"{name}@example.com",
                                            "password": "password123", "is_seller": seller})
    assert r.status_code == 201, r.text
    token = client.post("/auth/login", data={"username": f"{name}@example.com",
                                             "password": "password123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}", "_id": str(r.json()["id"])}


@pytest.fixture
def make_user(client):
    def make(name, seller=False):
        h = _register(client, name, seller)
        uid = int(h.pop("_id"))
        h_obj = dict(h)
        h_obj_id = uid
        return SimpleUser(h_obj, h_obj_id)
    return make


class SimpleUser(dict):
    """Behaves like a headers dict, plus .id"""

    def __init__(self, headers, uid):
        super().__init__(headers)
        self.id = uid


@pytest.fixture
def seller(make_user):
    return make_user("seller", seller=True)


@pytest.fixture
def alice(make_user):
    return make_user("alice")


@pytest.fixture
def bob(make_user):
    return make_user("bob")


@pytest.fixture
def make_item(client, seller):
    def make(title="Vintage Leica M3", price=150000, category="Cameras", story="Shot the 1968 Olympics.", **extra):
        r = client.post("/items/", json={"title": title, "story": story, "category": category,
                                         "price_cents": price, **extra}, headers=seller)
        assert r.status_code == 201, r.text
        return r.json()
    return make


@pytest.fixture
def item(make_item):
    return make_item()


@pytest.fixture
def buy(client):
    """Reserve -> order -> pay. Returns the final order JSON."""
    def run(user, item_id):
        assert client.post(f"/reservations/{item_id}", headers=user).status_code == 201
        order = client.post("/orders", json={"item_id": item_id}, headers=user).json()
        r = client.post(f"/orders/{order['id']}/pay", headers=user)
        assert r.status_code == 200, r.text
        return r.json()
    return run
