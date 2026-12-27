def test_create_and_get_item(client, item):
    r = client.get(f"/items/{item['id']}")
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Vintage Leica M3" and body["sold"] is False
    assert body["hold"] == {"on_hold": False, "held_by_you": False, "expires_in": None}


def test_item_validation(client, seller):
    base = {"title": "Lamp", "story": "s", "category": "Home", "price_cents": 100}
    assert client.post("/items/", json={**base, "price_cents": 0}, headers=seller).status_code == 422
    assert client.post("/items/", json={**base, "price_cents": -5}, headers=seller).status_code == 422
    assert client.post("/items/", json={**base, "title": "ab"}, headers=seller).status_code == 422
    assert client.post("/items/", json={**base, "image_url": "not a url"}, headers=seller).status_code == 422
    ok = client.post("/items/", json={**base, "image_url": "https://example.com/a.jpg"}, headers=seller)
    assert ok.status_code == 201 and ok.json()["image_url"] == "https://example.com/a.jpg"


def test_search_filters_and_pagination(client, make_item):
    make_item(title="Nike Air Max 1987", category="Shoes", price=15000, story="worn once")
    make_item(title="Adidas Samba", category="Shoes", price=9000, story="like new")
    make_item(title="Polaroid SX-70", category="Cameras", price=30000, story="Nike sticker on the back")
    make_item(title="Discount 50% off sign", category="Home", price=500, story="from a diner")

    def total(**p):
        return client.get("/items/", params=p).json()["total"]

    assert total() == 4
    assert total(search="nike") == 2                 # matches title OR story
    assert total(category="shoes") == 2              # case-insensitive
    assert total(min_price=9000, max_price=15000) == 2
    assert total(search="50%") == 1                  # % is treated as a character, not a wildcard
    assert total(search="%") == 1
    assert client.get("/items/", params={"min_price": 10, "max_price": 1}).status_code == 400

    page1 = client.get("/items/", params={"limit": 3, "page": 1}).json()
    page2 = client.get("/items/", params={"limit": 3, "page": 2}).json()
    assert len(page1["items"]) == 3 and page1["has_next"] is True
    assert len(page2["items"]) == 1 and page2["has_next"] is False
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})
    assert client.get("/items/", params={"limit": 500}).status_code == 400
    assert client.get("/items/categories").json() == ["Cameras", "Home", "Shoes"]


def test_only_owner_can_edit_or_delete(client, item, make_user):
    other = make_user("other_seller", seller=True)
    assert client.put(f"/items/{item['id']}", json={"price_cents": 1}, headers=other).status_code == 403
    assert client.delete(f"/items/{item['id']}", headers=other).status_code == 403


def test_edit_rules(client, item, seller, alice):
    r = client.put(f"/items/{item['id']}", json={"price_cents": 99}, headers=seller)
    assert r.status_code == 200 and r.json()["price_cents"] == 99
    assert client.put(f"/items/{item['id']}", json={"title": None}, headers=seller).status_code == 400

    # no price changes while a buyer has it on hold
    client.post(f"/reservations/{item['id']}", headers=alice)
    assert client.put(f"/items/{item['id']}", json={"price_cents": 5}, headers=seller).status_code == 409
    assert client.delete(f"/items/{item['id']}", headers=seller).status_code == 409


def test_sold_items_cannot_be_edited_or_deleted(client, item, seller, alice, buy):
    buy(alice, item["id"])
    assert client.put(f"/items/{item['id']}", json={"price_cents": 5}, headers=seller).status_code == 400
    assert client.delete(f"/items/{item['id']}", headers=seller).status_code == 400


def test_delete_unsold_item(client, item, seller):
    assert client.delete(f"/items/{item['id']}", headers=seller).status_code == 200
    assert client.get(f"/items/{item['id']}").status_code == 404


def test_seller_dashboard(client, make_item, seller, alice, buy):
    a = make_item(title="Item One")
    make_item(title="Item Two")
    buy(alice, a["id"])
    mine = client.get("/seller/items", headers=seller).json()
    assert mine["total"] == 2
    sales = client.get("/seller/orders", headers=seller).json()
    assert len(sales) == 1 and sales[0]["status"] == "PAID" and sales[0]["item"]["title"] == "Item One"
    assert client.get("/seller/items", headers=alice).status_code == 403
