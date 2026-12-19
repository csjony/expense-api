from tests.conftest import signup
from tests.test_expenses import add_expense


def test_monthly_report_compares_spending_with_budgets(client):
    h = signup(client)
    food = client.post("/categories", headers=h, json={"name": "Food"}).json()
    travel = client.post("/categories", headers=h, json={"name": "Travel"}).json()

    add_expense(client, h, amount="20.10", spent_on="2026-03-01", category_id=food["id"])
    add_expense(client, h, amount="9.90", spent_on="2026-03-31", category_id=food["id"])
    add_expense(client, h, amount="5.00", spent_on="2026-03-15")  # uncategorised
    add_expense(client, h, amount="99.00", spent_on="2026-04-01", category_id=food["id"])  # April

    r = client.put(f"/budgets/2026/3/{food['id']}", headers=h, json={"amount": "50.00"})
    assert r.status_code == 200
    # A budget with no spending yet still shows up.
    client.put(f"/budgets/2026/3/{travel['id']}", headers=h, json={"amount": "200"})

    report = client.get("/reports/monthly?year=2026&month=3", headers=h).json()
    assert report["total_spent"] == "35.00"
    rows = {row["category"]: row for row in report["categories"]}
    assert rows["Food"]["spent"] == "30.00"
    assert rows["Food"]["remaining"] == "20.00"
    assert rows["Travel"]["spent"] == "0"
    assert rows["Travel"]["remaining"] == "200.00"
    assert rows["Uncategorised"]["budget"] is None


def test_setting_a_budget_twice_replaces_it(client):
    h = signup(client)
    food = client.post("/categories", headers=h, json={"name": "Food"}).json()
    client.put(f"/budgets/2026/3/{food['id']}", headers=h, json={"amount": "50"})
    client.put(f"/budgets/2026/3/{food['id']}", headers=h, json={"amount": "80"})
    budgets = client.get("/budgets/2026/3", headers=h).json()
    assert len(budgets) == 1
    assert budgets[0]["amount"] == "80.00"


def test_trend_fills_months_with_no_spending(client):
    h = signup(client)
    add_expense(client, h, amount="10", spent_on="2026-01-15")
    add_expense(client, h, amount="30", spent_on="2026-03-02")
    trend = client.get("/reports/trend?months=3&until=2026-03-20", headers=h).json()
    assert trend == [
        {"month": "2026-01-01", "spent": "10.00"},
        {"month": "2026-02-01", "spent": "0"},
        {"month": "2026-03-01", "spent": "30.00"},
    ]


def test_reports_only_count_your_own_expenses(client):
    ana = signup(client, "ana@example.com")
    bo = signup(client, "bo@example.com")
    add_expense(client, ana, amount="40", spent_on="2026-03-05")
    report = client.get("/reports/monthly?year=2026&month=3", headers=bo).json()
    assert report["total_spent"] == "0"
