from tests.conftest import signup


def add_expense(client, headers, amount="12.50", spent_on="2026-03-10", **extra):
    r = client.post(
        "/expenses", headers=headers, json={"amount": amount, "spent_on": spent_on, **extra}
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_create_list_update_delete(client):
    h = signup(client)
    food = client.post("/categories", headers=h, json={"name": "Food"}).json()
    e = add_expense(client, h, category_id=food["id"], description="Lunch")

    page = client.get("/expenses", headers=h).json()
    assert page["total"] == 1
    assert page["items"][0]["amount"] == "12.50"  # decimals come back exact, as strings

    r = client.put(
        f"/expenses/{e['id']}",
        headers=h,
        json={"amount": "15.00", "spent_on": "2026-03-11", "category_id": food["id"]},
    )
    assert r.status_code == 200
    assert r.json()["amount"] == "15.00"

    assert client.delete(f"/expenses/{e['id']}", headers=h).status_code == 204
    assert client.get(f"/expenses/{e['id']}", headers=h).status_code == 404


def test_amount_must_be_positive_with_two_decimals(client):
    h = signup(client)
    for bad in ["0", "-5", "1.234"]:
        r = client.post("/expenses", headers=h, json={"amount": bad, "spent_on": "2026-03-10"})
        assert r.status_code == 422, bad


def test_filters_and_pagination(client):
    h = signup(client)
    for day in range(1, 6):
        add_expense(client, h, spent_on=f"2026-03-0{day}")
    page = client.get("/expenses?from=2026-03-02&to=2026-03-04", headers=h).json()
    assert page["total"] == 3
    assert [i["spent_on"] for i in page["items"]] == ["2026-03-04", "2026-03-03", "2026-03-02"]

    page = client.get("/expenses?limit=2&offset=2", headers=h).json()
    assert page["total"] == 5
    assert len(page["items"]) == 2


def test_users_cannot_see_or_change_each_others_data(client):
    ana = signup(client, "ana@example.com")
    bo = signup(client, "bo@example.com")
    expense = add_expense(client, ana)
    ana_category = client.post("/categories", headers=ana, json={"name": "Rent"}).json()

    # Bo gets a 404, the same as for something that doesn't exist.
    assert client.get(f"/expenses/{expense['id']}", headers=bo).status_code == 404
    assert client.delete(f"/expenses/{expense['id']}", headers=bo).status_code == 404
    assert client.get("/expenses", headers=bo).json()["total"] == 0
    # Bo can't file an expense under Ana's category either.
    r = client.post(
        "/expenses",
        headers=bo,
        json={"amount": "5", "spent_on": "2026-03-10", "category_id": ana_category["id"]},
    )
    assert r.status_code == 404


def test_deleting_a_category_keeps_its_expenses(client):
    h = signup(client)
    food = client.post("/categories", headers=h, json={"name": "Food"}).json()
    e = add_expense(client, h, category_id=food["id"])
    assert client.delete(f"/categories/{food['id']}", headers=h).status_code == 204
    assert client.get(f"/expenses/{e['id']}", headers=h).json()["category_id"] is None


def test_category_names_are_unique_per_user(client):
    ana = signup(client, "ana@example.com")
    bo = signup(client, "bo@example.com")
    assert client.post("/categories", headers=ana, json={"name": "Food"}).status_code == 201
    assert client.post("/categories", headers=ana, json={"name": "Food"}).status_code == 409
    assert client.post("/categories", headers=bo, json={"name": "Food"}).status_code == 201
