from tests.conftest import signup


def test_register_creates_household_with_starter_data(client):
    h = signup(client)
    me = client.get("/auth/me", headers=h).json()
    assert me["role"] == "owner"
    assert me["household"]["currency"] == "EUR"
    accounts = client.get("/accounts", headers=h).json()
    assert [a["name"] for a in accounts] == ["Main account"]
    names = {c["name"] for c in client.get("/categories", headers=h).json()}
    assert {"Groceries", "Housing", "Salary"} <= names


def test_duplicate_email_and_bad_login(client):
    signup(client)
    r = client.post("/auth/register", json={"email": "ana@example.com", "password": "x" * 12})
    assert r.status_code == 409
    r = client.post("/auth/token", data={"username": "ana@example.com", "password": "wrong-one-x"})
    assert r.status_code == 401


def test_protected_routes_need_a_token(client):
    assert client.get("/transactions").status_code == 401
    assert (
        client.get("/reports/overview", headers={"Authorization": "Bearer nope"}).status_code == 401
    )


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def token(client, password, email="ana@example.com"):
    return client.post("/auth/token", data={"username": email, "password": password})


def test_guessing_passwords_is_paused_even_for_the_right_one(client):
    signup(client)
    signup(client, "ben@example.com")
    for _ in range(10):
        assert token(client, "not the password").status_code == 401
    r = token(client, "correct horse battery")
    assert r.status_code == 429 and 0 < int(r.headers["retry-after"]) <= 900
    assert token(client, "correct horse battery", "ben@example.com").status_code == 200
    # An email with no account is paused the same way, so the pause gives nothing away.
    answers = [token(client, "x", "nobody@example.com").status_code for _ in range(11)]
    assert answers == [401] * 10 + [429]


def test_a_good_sign_in_clears_the_count(client):
    signup(client)
    for _ in range(3):
        for _ in range(9):
            token(client, "typo")
        assert token(client, "correct horse battery").status_code == 200


def test_changing_the_password_ends_other_sessions(client):
    laptop = signup(client)
    body = {"current_password": "wrong", "new_password": "a brand new password"}
    assert client.put("/auth/password", json=body, headers=laptop).status_code == 403
    body["current_password"] = "correct horse battery"
    fresh = client.put("/auth/password", json=body, headers=laptop).json()["access_token"]
    assert client.get("/auth/me", headers=laptop).status_code == 401
    h = {"Authorization": f"Bearer {fresh}"}
    assert client.get("/auth/me", headers=h).status_code == 200
    assert token(client, "correct horse battery").status_code == 401
    assert client.post("/auth/sign-out-everywhere", headers=h).status_code == 204
    assert client.get("/auth/me", headers=h).status_code == 401


def test_headers_and_limits(client):
    r = client.get("/auth/me")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-store"
    assert client.post("/auth/token", content=b"x" * (3 * 1024 * 1024 + 1)).status_code == 413
    bad = {"email": "nul@example.com", "password": "long enough pw", "name": "a\x00b"}
    assert client.post("/auth/register", json=bad).status_code == 422
