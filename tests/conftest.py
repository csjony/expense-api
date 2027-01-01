import os

# Tests run against a real PostgreSQL database (the reports use Postgres-only SQL).
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/expenses_test"
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("JWT_SECRET", "test-secret-not-for-production-0123456789")

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from alembic import command  # noqa: E402
from app.db import get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    """Builds the schema with the real migrations, so the tests check them too."""
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    engine = create_engine(TEST_DATABASE_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def client(engine):
    """Each test runs inside a transaction that is rolled back afterwards."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    app.dependency_overrides[get_db] = lambda: session
    yield TestClient(app)

    app.dependency_overrides.clear()
    session.close()
    transaction.rollback()
    connection.close()


def signup(
    client: TestClient,
    email: str = "ana@example.com",
    currency: str = "EUR",
    invite_code: str | None = None,
) -> dict:
    """Registers a user and returns the Authorization header for them."""
    password = "correct horse battery"
    r = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "currency": currency,
            "name": email[:3],
            "invite_code": invite_code,
        },
    )
    assert r.status_code == 201, r.text
    r = client.post("/auth/token", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def invite(client: TestClient, owner: dict, email: str, role: str = "member") -> str:
    r = client.post("/household/invites", json={"email": email, "role": role}, headers=owner)
    assert r.status_code == 201, r.text
    return r.json()["code"]


def first_account(client: TestClient, headers: dict) -> int:
    return client.get("/accounts", headers=headers).json()[0]["id"]


def category_id(client: TestClient, headers: dict, name: str) -> int:
    return next(
        c["id"] for c in client.get("/categories", headers=headers).json() if c["name"] == name
    )


def spend(client: TestClient, headers: dict, amount: str, day: str, **extra) -> dict:
    body = {"account_id": first_account(client, headers), "amount": amount, "occurred_on": day}
    body.update(extra)
    r = client.post("/transactions", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()
