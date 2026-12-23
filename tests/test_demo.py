from datetime import date
from decimal import Decimal

from app.config import get_settings
from app.db import get_db
from app.demo import DEMO_EMAIL, seed


def test_demo_seed_tells_a_year_of_story(client, monkeypatch):
    db = client.app.dependency_overrides[get_db]()
    seed(db)
    monkeypatch.setenv("EXPENSE_DEMO", "true")
    get_settings.cache_clear()
    try:
        r = client.post("/demo/sign-in")
        assert r.status_code == 200
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert client.get("/auth/me", headers=h).json()["email"] == DEMO_EMAIL
        assert client.post("/demo/sign-in", params={"as": "sam"}).status_code == 200

        overview = client.get("/reports/overview", headers=h).json()
        assert len(overview["accounts"]) == 4
        assert Decimal(overview["net_worth"]) > 0
        flow = client.get("/reports/cashflow", headers=h).json()
        assert len(flow) == 12 and all(Decimal(p["income"]) > 0 for p in flow[:-1])
        status = client.get(
            f"/budgets/{date.today().year}/{date.today().month}/status", headers=h
        ).json()
        assert len(status) == 7
        assert client.get("/recurring", headers=h).json()
        assert client.get("/activity", headers=h).json()["total"] >= 7
        assert client.post("/recurring/run", headers=h).json()["created"] == 0
    finally:
        get_settings.cache_clear()


def test_demo_sign_in_is_off_by_default(client):
    get_settings.cache_clear()
    assert client.post("/demo/sign-in").status_code == 404
    assert client.get("/config").json() == {"demo": False}
