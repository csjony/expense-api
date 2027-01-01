from decimal import Decimal

from tests.conftest import category_id, first_account, signup, spend


def test_balance_follows_income_spending_and_transfers(client):
    h = signup(client)
    main = first_account(client, h)
    savings = client.post(
        "/accounts", json={"name": "Savings", "kind": "savings"}, headers=h
    ).json()["id"]
    spend(
        client,
        h,
        "1000.00",
        "2026-03-01",
        kind="income",
        category_id=category_id(client, h, "Salary"),
    )
    spend(client, h, "40.00", "2026-03-02", category_id=category_id(client, h, "Groceries"))
    r = client.post(
        "/transfers",
        json={
            "from_account_id": main,
            "to_account_id": savings,
            "amount": "300",
            "occurred_on": "2026-03-03",
        },
        headers=h,
    )
    assert r.status_code == 201 and len(r.json()) == 2
    balances = {a["name"]: Decimal(a["balance"]) for a in client.get("/accounts", headers=h).json()}
    assert balances == {"Main account": Decimal("660.00"), "Savings": Decimal("300.00")}

    # Deleting one leg removes the whole transfer.
    client.delete(f"/transactions/{r.json()[0]['id']}", headers=h)
    balances = {a["name"]: Decimal(a["balance"]) for a in client.get("/accounts", headers=h).json()}
    assert balances["Savings"] == 0


def test_transfer_to_same_account_is_rejected(client):
    h = signup(client)
    main = first_account(client, h)
    r = client.post(
        "/transfers",
        json={
            "from_account_id": main,
            "to_account_id": main,
            "amount": "5",
            "occurred_on": "2026-03-03",
        },
        headers=h,
    )
    assert r.status_code == 422


def test_category_kind_must_match(client):
    h = signup(client)
    r = client.post(
        "/transactions",
        json={
            "account_id": first_account(client, h),
            "amount": "10",
            "occurred_on": "2026-03-01",
            "category_id": category_id(client, h, "Salary"),
        },
        headers=h,
    )
    assert r.status_code == 422


def test_filters_search_sort_and_totals(client):
    h = signup(client)
    groceries = category_id(client, h, "Groceries")
    spend(
        client,
        h,
        "12.00",
        "2026-03-01",
        merchant="Fresh Market",
        category_id=groceries,
        tags=["weekly"],
    )
    spend(client, h, "80.00", "2026-03-05", merchant="Shoe Shop")
    spend(client, h, "30.00", "2026-04-01", merchant="Fresh Market", category_id=groceries)

    page = client.get("/transactions", params={"q": "fresh", "sort": "largest"}, headers=h).json()
    assert [t["amount"] for t in page["items"]] == ["30.00", "12.00"]
    assert Decimal(page["sum_out"]) == Decimal("42.00")
    march = client.get(
        "/transactions", params={"from": "2026-03-01", "to": "2026-03-31"}, headers=h
    ).json()
    assert march["total"] == 2
    assert (
        client.get("/transactions", params={"uncategorised": True}, headers=h).json()["total"] == 1
    )
    assert client.get("/transactions", params={"tag": "weekly"}, headers=h).json()["total"] == 1


def test_update_and_csv_export(client):
    h = signup(client)
    t = spend(client, h, "7.50", "2026-03-01", merchant="Kiosk")
    body = {
        "account_id": t["account_id"],
        "amount": "8.25",
        "occurred_on": "2026-03-01",
        "merchant": "Kiosk",
    }
    assert client.put(f"/transactions/{t['id']}", json=body, headers=h).json()["amount"] == "8.25"
    r = client.get("/transactions/export.csv", headers=h)
    assert r.status_code == 200
    assert "Kiosk" in r.text and "-8.25" in r.text


def test_amount_must_be_positive(client):
    h = signup(client)
    body = {"account_id": first_account(client, h), "amount": "-3", "occurred_on": "2026-03-01"}
    assert client.post("/transactions", json=body, headers=h).status_code == 422


def test_export_keeps_formulas_as_text_and_search_takes_signs_literally(client):
    h = signup(client)
    spend(client, h, "1", "2026-03-01", merchant='=HYPERLINK("http://x","y")')
    spend(client, h, "2", "2026-03-02", merchant="50% off")
    spend(client, h, "3", "2026-03-03", merchant="500 things")
    assert "'=HYPERLINK" in client.get("/transactions/export.csv", headers=h).text
    found = client.get("/transactions", params={"q": "50%"}, headers=h).json()["items"]
    assert [t["merchant"] for t in found] == ["50% off"]


def test_a_category_in_use_keeps_its_kind(client):
    h = signup(client)
    groceries = category_id(client, h, "Groceries")
    spend(client, h, "4", "2026-03-01", category_id=groceries)
    url = f"/categories/{groceries}"
    r = client.put(url, json={"name": "Groceries", "kind": "income"}, headers=h)
    assert r.status_code == 409
    assert client.put(url, json={"name": "Food", "kind": "expense"}, headers=h).status_code == 200
