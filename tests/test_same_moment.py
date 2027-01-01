"""Two people (or one impatient one) doing the same thing at the same moment.

The other tests share one rolled-back transaction, which can't race with itself. These use
real connections, one per thread, and clean up afterwards.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import app
from tests.conftest import first_account, invite, signup

AT_ONCE = 8


@pytest.fixture
def live(engine):
    def own_session():
        with Session(engine, expire_on_commit=False) as session:
            yield session

    app.dependency_overrides[get_db] = own_session
    yield TestClient(app)
    app.dependency_overrides.clear()
    with engine.begin() as connection:
        connection.execute(
            text("TRUNCATE households, users, audit_events, sign_in_failures CASCADE")
        )


def together(calls):
    """Runs the calls in threads that all start at the same moment."""
    gate = Barrier(len(calls))

    def run(call):
        gate.wait()
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def test_the_same_statement_sent_twice_is_imported_once(live):
    h = signup(live)
    account = str(first_account(live, h))
    lines = [f"2026-01-{d:02},Shop {d},-{d}.50" for d in range(1, 29)]
    statement = "\n".join(["date,description,amount", *lines]).encode()

    def send():
        return live.post(
            "/imports/csv",
            data={"account_id": account, "commit": "true"},
            files={"file": ("bank.csv", statement, "text/csv")},
            headers=h,
        )

    answers = together([send] * AT_ONCE)
    assert [r.status_code for r in answers] == [200] * AT_ONCE
    assert sum(r.json()["imported"] for r in answers) == 28
    assert live.get("/transactions", headers=h).json()["total"] == 28


def test_bills_are_booked_once(live):
    h = signup(live)
    body = {
        "account_id": first_account(live, h),
        "amount": "9.99",
        "merchant": "Music",
        "cadence": "weekly",
        "next_date": (date.today() - timedelta(days=20)).isoformat(),
    }
    assert live.post("/recurring", json=body, headers=h).status_code == 201
    answers = together([lambda: live.post("/recurring/run", headers=h)] * AT_ONCE)
    assert sum(r.json()["created"] for r in answers) == 3
    assert live.get("/transactions", headers=h).json()["total"] == 3


def test_two_owners_cannot_demote_each_other(live):
    ana = signup(live)
    code = invite(live, ana, "ben@example.com", "owner")
    ben = signup(live, "ben@example.com", invite_code=code)
    ids = [m["id"] for m in live.get("/household", headers=ana).json()["members"]]
    for _ in range(5):
        calls = [
            lambda: live.put(f"/household/members/{ids[1]}", json={"role": "member"}, headers=ana),
            lambda: live.put(f"/household/members/{ids[0]}", json={"role": "member"}, headers=ben),
        ]
        assert sorted(r.status_code for r in together(calls)) == [200, 403]
        members = live.get("/household", headers=ana).json()["members"]
        owner = next(m for m in members if m["role"] == "owner")
        headers, other = (ana, ids[1]) if owner["id"] == ids[0] else (ben, ids[0])
        live.put(f"/household/members/{other}", json={"role": "owner"}, headers=headers)


def test_one_invitation_lets_one_person_in(live):
    code = invite(live, signup(live), "ben@example.com")
    body = {"email": "ben@example.com", "password": "correct horse battery", "invite_code": code}
    answers = together([lambda: live.post("/auth/register", json=body)] * 4)
    codes = sorted(r.status_code for r in answers)
    assert codes[0] == 201 and set(codes[1:]) <= {404, 409}


def test_deleting_the_same_transfer_from_both_sides(live):
    h = signup(live)
    main = first_account(live, h)
    savings = live.post("/accounts", json={"name": "Savings"}, headers=h).json()["id"]
    body = {
        "from_account_id": main,
        "to_account_id": savings,
        "amount": "50",
        "occurred_on": "2026-02-01",
    }
    sides = [t["id"] for t in live.post("/transfers", json=body, headers=h).json()]
    answers = together([lambda i=i: live.delete(f"/transactions/{i}", headers=h) for i in sides])
    assert sorted(r.status_code for r in answers)[0] == 204
    assert all(r.status_code in (204, 404, 409) for r in answers)
    assert live.get("/transactions", headers=h).json()["total"] == 0
