from datetime import date
from decimal import Decimal

from app.db import get_db
from app.models import User
from app.routers.budgets import budget_status
from tests.conftest import category_id, signup, spend


def test_budget_upsert_and_monthly_report(client):
    h = signup(client)
    groceries = category_id(client, h, "Groceries")
    client.put(f"/budgets/2026/3/{groceries}", json={"amount": "100"}, headers=h)
    client.put(f"/budgets/2026/3/{groceries}", json={"amount": "150"}, headers=h)
    assert client.get("/budgets/2026/3", headers=h).json()[0]["amount"] == "150.00"
    spend(client, h, "60.00", "2026-03-10", category_id=groceries)
    spend(
        client,
        h,
        "2000.00",
        "2026-03-25",
        kind="income",
        category_id=category_id(client, h, "Salary"),
    )

    report = client.get("/reports/monthly", params={"year": 2026, "month": 3}, headers=h).json()
    assert Decimal(report["total_spent"]) == Decimal("60.00")
    assert Decimal(report["total_income"]) == Decimal("2000.00")
    row = report["categories"][0]
    assert row["category"] == "Groceries" and Decimal(row["remaining"]) == Decimal("90.00")


def test_budget_status_projects_pace(client, engine):
    h = signup(client)
    groceries = category_id(client, h, "Groceries")
    client.put(f"/budgets/2026/4/{groceries}", json={"amount": "300"}, headers=h)
    spend(client, h, "150.00", "2026-04-05", category_id=groceries)
    db = client.app.dependency_overrides[get_db]()
    user = db.query(User).filter_by(email="ana@example.com").one()
    # On the 10th, 150 of 300 is 50%, but at that pace April ends at 450: a warning.
    (status,) = budget_status(db, user, 2026, 4, date(2026, 4, 10))
    assert status.percent == 50 and status.level == "warning"
    assert status.projected == Decimal("450.00")
    (status,) = budget_status(db, user, 2026, 4, date(2026, 4, 30))
    assert status.level == "ok"


def test_cashflow_fills_empty_months(client):
    h = signup(client)
    spend(client, h, "10.00", "2026-01-15")
    spend(client, h, "25.00", "2026-03-15")
    rows = client.get(
        "/reports/cashflow", params={"months": 3, "until": "2026-03-31"}, headers=h
    ).json()
    assert [r["month"] for r in rows] == ["2026-01-01", "2026-02-01", "2026-03-01"]
    assert [Decimal(r["spent"]) for r in rows] == [Decimal("10"), Decimal("0"), Decimal("25")]


def test_insights_compare_months(client):
    h = signup(client)
    out = category_id(client, h, "Eating out")
    spend(client, h, "20.00", "2026-02-03", merchant="Pizza Place", category_id=out)
    spend(client, h, "90.00", "2026-03-03", merchant="Pizza Place", category_id=out)
    data = client.get("/reports/insights", params={"year": 2026, "month": 3}, headers=h).json()
    assert data["top_merchants"][0] == {"merchant": "Pizza Place", "total": "90.00", "count": 1}
    change = data["category_changes"][0]
    assert change["category"] == "Eating out" and Decimal(change["change"]) == Decimal("70.00")
    assert len(data["daily"]) == 31


def test_overview(client):
    h = signup(client)
    today = date.today()
    spend(client, h, "15.00", today.isoformat())
    data = client.get("/reports/overview", headers=h).json()
    assert Decimal(data["month_spent"]) == Decimal("15.00")
    assert Decimal(data["net_worth"]) == Decimal("-15.00")
    assert any("overdrawn" in a["message"] for a in data["alerts"])
