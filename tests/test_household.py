from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from app.db import get_db
from app.main import app
from app.models import Invite
from tests.conftest import first_account, invite, signup, spend


def test_invite_joins_household_and_shares_data(client):
    owner = signup(client)
    code = invite(client, owner, "ben@example.com")
    spend(client, owner, "12.50", "2026-03-02", merchant="Bakery")

    ben = signup(client, "ben@example.com", invite_code=code)
    me = client.get("/auth/me", headers=ben).json()
    assert me["role"] == "member"
    items = client.get("/transactions", headers=ben).json()["items"]
    assert [t["merchant"] for t in items] == ["Bakery"]
    detail = client.get("/household", headers=owner).json()
    assert len(detail["members"]) == 2 and detail["invites"] == []


def test_viewer_can_read_but_not_write(client):
    owner = signup(client)
    code = invite(client, owner, "vi@example.com", "viewer")
    viewer = signup(client, "vi@example.com", invite_code=code)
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


def register(client, email, code):
    body = {"email": email, "password": "correct horse battery", "invite_code": code}
    return client.post("/auth/register", json=body).status_code


def test_knowing_the_invited_email_is_not_enough_to_join(client):
    """Registration doesn't check who owns an email, so typing one that was invited must not
    open another family's money."""
    owner = signup(client)
    spend(client, owner, "950.00", "2026-03-02", merchant="Rent")
    invite(client, owner, "ben@example.com", "owner")
    stranger = signup(client, "ben@example.com")
    assert client.get("/transactions", headers=stranger).json()["total"] == 0
    assert len(client.get("/household", headers=owner).json()["members"]) == 1


def test_an_invitation_works_once_for_its_email_until_it_expires(client):
    owner = signup(client)
    old = invite(client, owner, "ben@example.com")
    code = invite(client, owner, "ben@example.com", "viewer")
    assert "code" not in client.get("/household", headers=owner).json()["invites"][0]
    assert register(client, "ben@example.com", old) == 404  # replaced by the newer one
    assert register(client, "eve@example.com", code) == 404  # someone else's
    assert register(client, "ben@example.com", code) == 201
    assert register(client, "ben2@example.com", code) == 404

    late = invite(client, owner, "kim@example.com")
    db = app.dependency_overrides[get_db]()
    db.execute(update(Invite).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert register(client, "kim@example.com", late) == 404


def test_removing_a_member_ends_their_access_at_once(client):
    owner = signup(client)
    ben = signup(client, "ben@example.com", invite_code=invite(client, owner, "ben@example.com"))
    spend(client, ben, "12.00", "2026-03-02", merchant="Ben's lunch")
    ben_id = client.get("/auth/me", headers=ben).json()["id"]
    owner_id = client.get("/auth/me", headers=owner).json()["id"]
    assert client.delete(f"/household/members/{owner_id}", headers=ben).status_code == 403
    assert client.delete(f"/household/members/{owner_id}", headers=owner).status_code == 409

    assert client.delete(f"/household/members/{ben_id}", headers=owner).status_code == 204
    # The same token now opens only Ben's own, empty household.
    assert client.get("/transactions", headers=ben).json()["total"] == 0
    assert client.get("/auth/me", headers=ben).json()["role"] == "owner"
    assert client.get("/transactions", headers=owner).json()["total"] == 1
    latest = client.get("/activity", headers=owner).json()["items"][0]
    assert latest["summary"] == "Removed ben"


def test_a_member_can_leave(client):
    owner = signup(client)
    ben = signup(client, "ben@example.com", invite_code=invite(client, owner, "ben@example.com"))
    ben_id = client.get("/auth/me", headers=ben).json()["id"]
    assert client.delete(f"/household/members/{ben_id}", headers=ben).status_code == 204
    assert len(client.get("/household", headers=owner).json()["members"]) == 1


def test_someone_with_an_account_can_join_and_come_back(client):
    owner = signup(client)
    ben = signup(client, "ben@example.com")
    spend(client, ben, "5.00", "2026-03-02")
    join = {"invite_code": invite(client, owner, "ben@example.com")}
    # Ben's own household has money in it, so it isn't quietly dropped, and the code still works.
    assert client.post("/household/join", json=join, headers=ben).status_code == 409
    mine = client.get("/transactions", headers=ben).json()["items"][0]["id"]
    client.delete(f"/transactions/{mine}", headers=ben)
    r = client.post("/household/join", json=join, headers=ben)
    assert r.status_code == 200 and r.json()["role"] == "member"
    assert client.post("/household/join", json=join, headers=ben).status_code == 404

    client.delete(f"/household/members/{r.json()['id']}", headers=owner)
    again = {"invite_code": invite(client, owner, "ben@example.com", "viewer")}
    assert client.post("/household/join", json=again, headers=ben).json()["role"] == "viewer"
