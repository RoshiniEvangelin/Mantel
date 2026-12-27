import io
import struct
import zlib


def tiny_png() -> bytes:
    """A real 1x1 PNG, built by hand so tests need no image files."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"\x00\xff\x00\x00"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_items_include_seller_name(client, item):
    body = client.get(f"/items/{item['id']}").json()
    assert body["seller"] == {"id": body["seller_id"], "username": "seller"}
    assert client.get("/items/").json()["items"][0]["seller"]["username"] == "seller"


def test_edit_bio(client, alice):
    r = client.put("/me", json={"bio": "  I collect old cameras.  "}, headers=alice)
    assert r.status_code == 200 and r.json()["bio"] == "I collect old cameras."
    assert client.get("/me", headers=alice).json()["bio"] == "I collect old cameras."
    assert client.put("/me", json={"bio": "x" * 501}, headers=alice).status_code == 422
    assert client.put("/me", json={"bio": ""}, headers=alice).json()["bio"] is None


def test_public_profile(client, make_item, seller, alice, buy):
    client.put("/me", json={"bio": "Vintage everything."}, headers=seller)
    a = make_item(title="First piece")
    make_item(title="Second piece")
    buy(alice, a["id"])
    p = client.get("/users/seller").json()
    assert p["bio"] == "Vintage everything." and p["is_seller"] is True
    assert p["items_sold"] == 1
    assert [i["title"] for i in p["items"]] == ["Second piece", "First piece"]  # unsold first
    assert "email" not in str(p)  # private details never leak
    assert client.get("/users/nobody").status_code == 404


def test_saved_items(client, make_item, alice, bob):
    a, b = make_item(title="Lamp one"), make_item(title="Lamp two")
    assert client.put(f"/me/saved/{a['id']}", headers=alice).status_code == 204
    assert client.put(f"/me/saved/{a['id']}", headers=alice).status_code == 204  # idempotent
    client.put(f"/me/saved/{b['id']}", headers=alice)
    assert [i["title"] for i in client.get("/me/saved", headers=alice).json()] == ["Lamp two", "Lamp one"]
    assert client.get("/me/saved", headers=bob).json() == []
    assert client.delete(f"/me/saved/{a['id']}", headers=alice).status_code == 204
    assert [i["title"] for i in client.get("/me/saved", headers=alice).json()] == ["Lamp two"]
    assert client.put("/me/saved/99999", headers=alice).status_code == 404
    assert client.get("/me/saved").status_code == 401


def test_stats(client, make_item, alice, buy):
    a = make_item(title="Piece A")
    make_item(title="Piece B")
    buy(alice, a["id"])
    assert client.get("/stats").json() == {"items_available": 1, "items_sold": 1, "sellers": 1}


def test_upload_and_serve_image(client, seller):
    png = tiny_png()
    r = client.post("/images", files={"file": ("photo.png", io.BytesIO(png), "image/png")}, headers=seller)
    assert r.status_code == 201, r.text
    url = r.json()["url"]
    path = url.split("8000", 1)[1]
    got = client.get(path)
    assert got.status_code == 200 and got.content == png
    assert got.headers["content-type"] == "image/png" and "immutable" in got.headers["cache-control"]
    # the URL works as a listing photo
    item = client.post("/items/", json={"title": "With photo", "story": "s", "category": "c", "price_cents": 100,
                                        "image_url": url}, headers=seller)
    assert item.status_code == 201 and item.json()["image_url"] == url


def test_upload_rejects_fakes_big_files_and_non_sellers(client, seller, alice, monkeypatch):
    fake = b"#!/bin/sh\nrm -rf /\n"
    r = client.post("/images", files={"file": ("photo.png", io.BytesIO(fake), "image/png")}, headers=seller)
    assert r.status_code == 415  # the name and type say PNG; the bytes say otherwise

    from app.core.config import settings
    monkeypatch.setattr(settings, "MAX_UPLOAD_BYTES", 50)
    big = tiny_png() + b"\x00" * 100
    assert client.post("/images", files={"file": ("big.png", io.BytesIO(big), "image/png")},
                       headers=seller).status_code == 413

    assert client.post("/images", files={"file": ("p.png", io.BytesIO(tiny_png()), "image/png")},
                       headers=alice).status_code == 403
    assert client.get("/images/does-not-exist").status_code == 404
