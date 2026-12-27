def test_register_login_and_me(client):
    r = client.post("/auth/register", json={"username": "maya", "email": "Maya@Example.com", "password": "password123"})
    assert r.status_code == 201
    assert r.json()["email"] == "maya@example.com" and r.json()["is_seller"] is False
    assert "password" not in str(r.json()) and "hash" not in str(r.json())

    # email login is case-insensitive
    token = client.post("/auth/login", data={"username": "MAYA@example.com", "password": "password123"}).json()["access_token"]
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["username"] == "maya"


def test_duplicate_email_and_username_rejected(client, alice):
    r = client.post("/auth/register", json={"username": "other", "email": "ALICE@example.com", "password": "password123"})
    assert r.status_code == 400 and "Email" in r.json()["detail"]
    r = client.post("/auth/register", json={"username": "alice", "email": "new@example.com", "password": "password123"})
    assert r.status_code == 400 and "Username" in r.json()["detail"]


def test_bad_login_gives_same_message_for_unknown_user_and_wrong_password(client, alice):
    a = client.post("/auth/login", data={"username": "alice@example.com", "password": "wrongwrong"})
    b = client.post("/auth/login", data={"username": "nobody@example.com", "password": "password123"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_weak_input_rejected(client):
    assert client.post("/auth/register", json={"username": "ab", "email": "a@b.com", "password": "password123"}).status_code == 422
    assert client.post("/auth/register", json={"username": "abc", "email": "a@b.com", "password": "short"}).status_code == 422
    assert client.post("/auth/register", json={"username": "a b c", "email": "a@b.com", "password": "password123"}).status_code == 422


def test_protected_routes_need_valid_token(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_become_seller(client, alice):
    assert client.post("/items/", json={"title": "Thing", "story": "s", "category": "c", "price_cents": 100},
                       headers=alice).status_code == 403
    assert client.post("/me/become-seller", headers=alice).json()["is_seller"] is True
    assert client.post("/items/", json={"title": "Thing", "story": "s", "category": "c", "price_cents": 100},
                       headers=alice).status_code == 201
