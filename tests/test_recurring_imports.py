import calendar
from datetime import date, timedelta

import pytest

from app.db import get_db
from app.main import app
from app.routers.imports import parse_amount
from app.routers.recurring import run_due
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


def add_rule(client, h, day: date, **extra) -> dict:
    body = {
        "account_id": first_account(client, h),
        "amount": "900.00",
        "merchant": "Rent",
        "next_date": day.isoformat(),
        **extra,
    }
    r = client.post("/recurring", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_a_rule_on_the_31st_comes_back_to_the_31st(client):
    """Booked month by month, as it is in real life, not caught up in one go."""
    h = signup(client)
    year = date.today().year
    add_rule(client, h, date(year, 1, 31))
    db = app.dependency_overrides[get_db]()
    household = client.get("/auth/me", headers=h).json()["household"]["id"]
    for month in range(1, 7):
        run_due(db, household, date(year, month + 1, 1))
        db.commit()
    page = client.get("/transactions?sort=oldest", headers=h).json()["items"]
    days = [date.fromisoformat(t["occurred_on"]).day for t in page]
    assert days == [31, calendar.monthrange(year, 2)[1], 31, 30, 31, 30]


def test_editing_a_rule_keeps_its_day_unless_the_date_changes(client):
    h = signup(client)
    year = date.today().year
    rule = add_rule(client, h, date(year, 1, 31))
    db = app.dependency_overrides[get_db]()
    household = client.get("/auth/me", headers=h).json()["household"]["id"]
    run_due(db, household, date(year, 2, 1))
    db.commit()
    shown = client.get("/recurring", headers=h).json()[0]
    body = {"account_id": rule["account_id"], "amount": "950", "merchant": "Rent"}
    same = {**body, "next_date": shown["next_date"]}
    assert client.put(f"/recurring/{rule['id']}", json=same, headers=h).status_code == 200
    run_due(db, household, date(year, 3, 1))
    db.commit()
    assert client.get("/recurring", headers=h).json()[0]["next_date"] == f"{year}-03-31"


def test_a_rule_cannot_start_decades_ago_or_be_run_into_the_future(client):
    h = signup(client)
    body = {
        "account_id": first_account(client, h),
        "amount": "1",
        "merchant": "x",
        "next_date": "1900-01-01",
    }
    assert client.post("/recurring", json=body, headers=h).status_code == 422
    add_rule(client, h, date.today() + timedelta(days=5), cadence="weekly")
    assert client.post("/recurring/run?today=2100-01-01", headers=h).json()["created"] == 0


def test_an_account_with_bills_cannot_be_archived(client):
    h = signup(client)
    rule = add_rule(client, h, date.today() + timedelta(days=5))
    body = {"name": "Main account", "archived": True}
    url = f"/accounts/{rule['account_id']}"
    assert client.put(url, json=body, headers=h).status_code == 409
    client.delete(f"/recurring/{rule['id']}", headers=h)
    assert client.put(url, json=body, headers=h).status_code == 200


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("1.234,56", "1234.56"),
        ("(12.5)", "-12.50"),
        ("-5", "-5.00"),
        ("nan", None),
        ("inf", None),
        ("1e99", None),
        ("99999999999", None),
    ],
)
def test_amounts_from_bank_files(raw, value):
    amount = parse_amount(raw)
    assert (None if amount is None else str(amount)) == value


def test_a_file_with_impossible_values_is_read_not_crashed_on(client):
    h = signup(client)
    account = str(first_account(client, h))

    def send(data: bytes):
        files = {"file": ("x.csv", data, "text/csv")}
        form = {"account_id": account, "commit": "true"}
        return client.post("/imports/csv", data=form, files=files, headers=h)

    rows = b"date,description,amount\n2026-01-02,a\x00b,nan\n2026-01-03,ok,-3\n2026-01-04,z,1e99\n"
    r = send(rows).json()
    assert (r["imported"], r["errors"]) == (1, 2)
    # The same payment written as -3.00 in a later export is still the same payment.
    assert send(b"date,description,amount\n2026-01-03,ok,-3.00\n").json()["duplicates"] == 1
    assert send(b"date,description,amount\n" + b"2026-01-03,ok,-3\n" * 5001).status_code == 422
