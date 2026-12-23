from datetime import date, timedelta

from tests.conftest import category_id, first_account, signup


def test_recurring_books_due_payments_once(client):
    h = signup(client)
    start = date.today() - timedelta(days=65)
    r = client.post(
        "/recurring",
        json={
            "account_id": first_account(client, h),
            "category_id": category_id(client, h, "Subscriptions"),
            "amount": "9.99",
            "merchant": "Music streaming",
            "next_date": start.isoformat(),
        },
        headers=h,
    )
    assert r.status_code == 201
    created = client.post("/recurring/run", headers=h).json()["created"]
    assert created in (2, 3)  # depends on month lengths
    assert client.post("/recurring/run", headers=h).json()["created"] == 0
    items = client.get("/transactions", headers=h).json()["items"]
    assert len(items) == created and all(t["recurring"] for t in items)
    rule = client.get("/recurring", headers=h).json()[0]
    assert date.fromisoformat(rule["next_date"]) > date.today()


CSV = """Date;Description;Amount
03.02.2026;FRESH MARKET 123;-23,40
04.02.2026;Salary Northwind;2.500,00
05.02.2026;Unknown shop;-1.234,56
not a date;Broken;-1
"""


def test_csv_import_preview_commit_and_dedupe(client):
    h = signup(client)
    account = first_account(client, h)

    def upload(commit: bool):
        return client.post(
            "/imports/csv",
            data={"account_id": str(account), "commit": str(commit).lower()},
            files={"file": ("bank.csv", CSV.encode(), "text/csv")},
            headers=h,
        )

    preview = upload(False).json()
    assert preview["new"] == 3 and preview["errors"] == 1 and preview["imported"] == 0
    rows = {r["merchant"]: r for r in preview["rows"]}
    assert rows["FRESH MARKET 123"]["category"] == "Groceries"
    assert (
        rows["Salary Northwind"]["kind"] == "income"
        and rows["Salary Northwind"]["amount"] == "2500.00"
    )
    assert rows["Unknown shop"]["amount"] == "1234.56"
    assert client.get("/transactions", headers=h).json()["total"] == 0

    assert upload(True).json()["imported"] == 3
    again = upload(True).json()
    assert again["duplicates"] == 3 and again["imported"] == 0
    assert client.get("/transactions", headers=h).json()["total"] == 3


def test_csv_without_needed_columns_is_rejected(client):
    h = signup(client)
    r = client.post(
        "/imports/csv",
        data={"account_id": str(first_account(client, h))},
        files={"file": ("x.csv", b"foo,bar\n1,2\n", "text/csv")},
        headers=h,
    )
    assert r.status_code == 422
