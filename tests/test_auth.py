from tests.conftest import signup


def test_register_login_and_me(client):
    headers = signup(client, "Ana@Example.com")
    r = client.get("/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["email"] == "ana@example.com"  # stored in lower case


def test_duplicate_email_is_rejected(client):
    signup(client)
    r = client.post(
        "/auth/register", json={"email": "ana@example.com", "password": "another long password"}
    )
    assert r.status_code == 409


def test_short_password_is_rejected(client):
    r = client.post("/auth/register", json={"email": "bo@example.com", "password": "short"})
    assert r.status_code == 422


def test_wrong_password_and_unknown_email_get_the_same_answer(client):
    signup(client)
    wrong = client.post("/auth/token", data={"username": "ana@example.com", "password": "nope"})
    unknown = client.post("/auth/token", data={"username": "who@example.com", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_protected_routes_need_a_valid_token(client):
    assert client.get("/expenses").status_code == 401
    r = client.get("/expenses", headers={"Authorization": "Bearer not-a-real-token"})
    assert r.status_code == 401


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
