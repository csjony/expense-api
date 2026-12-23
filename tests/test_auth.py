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
