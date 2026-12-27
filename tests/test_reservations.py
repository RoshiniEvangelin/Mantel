import time

from app.core.config import settings


def test_reserve_and_see_hold(client, item, alice, bob):
    r = client.post(f"/reservations/{item['id']}", headers=alice)
    assert r.status_code == 201 and r.json()["expires_in"] == settings.RESERVATION_TTL

    # The public sees THAT it's held, never WHO holds it
    public = client.get(f"/reservations/{item['id']}").json()
    assert public["on_hold"] is True and public["held_by_you"] is False
    assert "user" not in str(public)
    assert client.get(f"/reservations/{item['id']}", headers=alice).json()["held_by_you"] is True
    assert client.get(f"/items/{item['id']}", headers=alice).json()["hold"]["held_by_you"] is True

    r = client.post(f"/reservations/{item['id']}", headers=bob)
    assert r.status_code == 409 and "Someone else" in r.json()["detail"]
    r = client.post(f"/reservations/{item['id']}", headers=alice)
    assert r.status_code == 409 and "already" in r.json()["detail"]


def test_cannot_reserve_bad_items(client, item, seller, alice, bob, buy):
    assert client.post("/reservations/99999", headers=alice).status_code == 404
    assert client.post(f"/reservations/{item['id']}", headers=seller).status_code == 400  # own item
    buy(alice, item["id"])
    assert client.post(f"/reservations/{item['id']}", headers=bob).status_code == 409    # sold


def test_cancel_only_your_own_hold(client, item, alice, bob):
    client.post(f"/reservations/{item['id']}", headers=alice)
    assert client.delete(f"/reservations/{item['id']}", headers=bob).status_code == 403
    assert client.delete(f"/reservations/{item['id']}", headers=alice).status_code == 200
    assert client.delete(f"/reservations/{item['id']}", headers=alice).status_code == 404
    assert client.post(f"/reservations/{item['id']}", headers=bob).status_code == 201  # free again


def test_hold_expires_by_itself(client, item, alice, bob):
    settings.RESERVATION_TTL = 1
    client.post(f"/reservations/{item['id']}", headers=alice)
    assert client.post(f"/reservations/{item['id']}", headers=bob).status_code == 409
    time.sleep(1.6)
    assert client.get(f"/reservations/{item['id']}").json()["on_hold"] is False
    assert client.post(f"/reservations/{item['id']}", headers=bob).status_code == 201


def test_my_reservations(client, make_item, alice, bob):
    a, b, c = make_item(title="AAA"), make_item(title="BBB"), make_item(title="CCC")
    client.post(f"/reservations/{a['id']}", headers=alice)
    client.post(f"/reservations/{b['id']}", headers=alice)
    client.post(f"/reservations/{c['id']}", headers=bob)
    mine = client.get("/reservations/mine", headers=alice).json()
    assert sorted(m["title"] for m in mine) == ["AAA", "BBB"]
    client.delete(f"/reservations/{a['id']}", headers=alice)
    assert [m["title"] for m in client.get("/reservations/mine", headers=alice).json()] == ["BBB"]


def test_release_never_deletes_someone_elses_hold():
    """The compare-and-delete script: releasing as the wrong user must do nothing."""
    from app.core.redis import redis_client
    from app.services.reservation_service import hold_key, reservation_service

    redis_client.set(hold_key(42), 7, ex=60)
    assert reservation_service.release(42, user_id=8) is False
    assert redis_client.get(hold_key(42)) == "7"
    assert reservation_service.release(42, user_id=7) is True
    assert redis_client.get(hold_key(42)) is None
