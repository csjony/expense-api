from datetime import date

from app.config import get_settings, neon_database_url
from app.db import get_db
from app.demo import seed
from app.main import app


def test_demo_sign_in_does_not_exist_outside_the_demo(client):
    assert client.get("/config").json() == {"demo": False}
    assert client.post("/demo/sign-in").status_code == 404


def test_demo_data_and_one_click_sign_in(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "expense_demo", True)
    seed(app.dependency_overrides[get_db](), today=date(2026, 12, 22))

    token = client.post("/demo/sign-in").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    report = client.get("/reports/monthly?year=2026&month=11", headers=headers).json()
    names = {c["category"] for c in report["categories"]}
    assert {"Groceries", "Rent", "Transport", "Eating out", "Subscriptions", "Health"} == names
    assert all(c["budget"] is not None for c in report["categories"])
    trend = client.get("/reports/trend?months=4&until=2026-12-22", headers=headers).json()
    assert [t["month"] for t in trend] == ["2026-09-01", "2026-10-01", "2026-11-01", "2026-12-01"]
    assert all(float(t["spent"]) > 1000 for t in trend)


def test_seeding_twice_replaces_the_demo_data(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "expense_demo", True)
    db = app.dependency_overrides[get_db]()
    seed(db, today=date(2026, 12, 22))
    seed(db, today=date(2026, 12, 22))
    token = client.post("/demo/sign-in").json()["access_token"]
    cats = client.get("/categories", headers={"Authorization": f"Bearer {token}"}).json()
    assert len(cats) == 6


def test_the_web_app_is_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Spendwise" in r.text
    assert client.get("/static/app.js").status_code == 200


def test_neon_connection_string_becomes_the_app_url():
    url = "postgresql://alex:secret@ep-cool-1.eu-central-1.aws.neon.tech/neondb?sslmode=require"
    assert neon_database_url(url, "expenses") == (
        "postgresql+psycopg://alex:secret@ep-cool-1.eu-central-1.aws.neon.tech/expenses?sslmode=require"
    )
