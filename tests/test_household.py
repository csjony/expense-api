from tests.conftest import first_account, signup, spend


def test_invite_joins_household_and_shares_data(client):
    owner = signup(client)
    r = client.post("/household/invites", json={"email": "ben@example.com"}, headers=owner)
    assert r.status_code == 201
    spend(client, owner, "12.50", "2026-03-02", merchant="Bakery")

    ben = signup(client, "ben@example.com")
    me = client.get("/auth/me", headers=ben).json()
    assert me["role"] == "member"
    items = client.get("/transactions", headers=ben).json()["items"]
    assert [t["merchant"] for t in items] == ["Bakery"]
    detail = client.get("/household", headers=owner).json()
    assert len(detail["members"]) == 2 and detail["invites"] == []


def test_viewer_can_read_but_not_write(client):
    owner = signup(client)
    client.post(
        "/household/invites", json={"email": "vi@example.com", "role": "viewer"}, headers=owner
    )
    viewer = signup(client, "vi@example.com")
    assert client.get("/transactions", headers=viewer).status_code == 200
    body = {"account_id": first_account(client, viewer), "amount": "5", "occurred_on": "2026-03-01"}
    assert client.post("/transactions", json=body, headers=viewer).status_code == 403
    assert (
        client.post(
            "/household/invites", json={"email": "x@example.com"}, headers=viewer
        ).status_code
        == 403
    )


def test_households_are_isolated(client):
    ana = signup(client)
    t = spend(client, ana, "9.99", "2026-03-03")
    eve = signup(client, "eve@example.com")
    assert client.get(f"/transactions/{t['id']}", headers=eve).status_code == 404
    assert client.delete(f"/transactions/{t['id']}", headers=eve).status_code == 404
    assert client.get("/transactions", headers=eve).json()["total"] == 0


def test_last_owner_cannot_be_demoted(client):
    owner = signup(client)
    me = client.get("/auth/me", headers=owner).json()
    r = client.put(f"/household/members/{me['id']}", json={"role": "member"}, headers=owner)
    assert r.status_code == 409


def test_activity_log_records_changes(client):
    h = signup(client)
    spend(client, h, "20.00", "2026-03-04", merchant="Cinema")
    actions = [e["action"] for e in client.get("/activity", headers=h).json()["items"]]
    assert actions[0] == "transaction.created"
    assert "member.joined" in actions
