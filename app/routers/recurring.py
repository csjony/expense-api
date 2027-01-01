from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import RecurringRule, Transaction, User
from app.routers.transactions import check_category, open_account
from app.schemas import RecurringIn, RecurringOut, RecurringRun
from app.scope import audit, get_in_household, money, require_writer

router = APIRouter(prefix="/recurring", tags=["recurring"])

PER_MONTH = {"weekly": Decimal("52") / 12, "monthly": Decimal("1"), "yearly": Decimal("1") / 12}


# How far back a rule may start. Booking catches up on every missed payment, so a start in
# the year 1900 would write thousands of them.
FURTHEST_BACK = timedelta(days=400)


def advance(day: date, cadence: str, anchor: int) -> date:
    (
        """The next date after `day`. Monthly and yearly keep the rule's own day
    (`anchor`, stored with the rule): the 31st lands on April 30th and is back on May 31st."""
        ""
    )
    if cadence == "weekly":
        return day + timedelta(days=7)
    months = 1 if cadence == "monthly" else 12
    y, m = divmod(day.month - 1 + months, 12)
    year, month = day.year + y, m + 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(anchor, last))


def rule_out(r: RecurringRule) -> RecurringOut:
    return RecurringOut(
        id=r.id,
        account_id=r.account_id,
        account=r.account.name,
        category_id=r.category_id,
        category=r.category.name if r.category else None,
        kind=r.kind,  # type: ignore[arg-type]
        amount=r.amount,
        merchant=r.merchant,
        cadence=r.cadence,
        next_date=r.next_date,
        active=r.active,
        monthly=(r.amount * PER_MONTH[r.cadence]).quantize(Decimal("0.01")),
    )


def run_due(db: Session, household_id: int, today: date, actor_id: int | None = None) -> int:
    """Turns every due occurrence of every active rule into a transaction, up to today.

    Rows are locked (FOR UPDATE) so two requests running at once can't book the same
    occurrence twice."""
    rules = db.scalars(
        select(RecurringRule)
        .where(
            RecurringRule.household_id == household_id,
            RecurringRule.active.is_(True),
            RecurringRule.next_date <= today,
        )
        .with_for_update(of=RecurringRule)
    ).unique()
    created = 0
    for rule in rules:
        while rule.next_date <= today:
            db.add(
                Transaction(
                    household_id=household_id,
                    account_id=rule.account_id,
                    category_id=rule.category_id,
                    created_by=actor_id,
                    kind=rule.kind,
                    direction=1 if rule.kind == "income" else -1,
                    amount=rule.amount,
                    occurred_on=rule.next_date,
                    merchant=rule.merchant,
                    recurring_id=rule.id,
                )
            )
            rule.next_date = advance(rule.next_date, rule.cadence, rule.day_of_month)
            created += 1
    return created


def check_start(day: date) -> None:
    if not date.today() - FURTHEST_BACK <= day <= date.today() + timedelta(days=3660):
        raise HTTPException(
            422,
            "The next date has to be within the last year or the next ten",
        )


@router.get("", response_model=list[RecurringOut])
def list_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rules = db.scalars(
        select(RecurringRule)
        .where(RecurringRule.household_id == user.household_id)
        .order_by(RecurringRule.active.desc(), RecurringRule.next_date)
    ).unique()
    return [rule_out(r) for r in rules]


@router.post("", response_model=RecurringOut, status_code=status.HTTP_201_CREATED)
def create_rule(
    body: RecurringIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    require_writer(user)
    open_account(db, user, body.account_id)
    check_category(db, user, body.category_id, body.kind)
    check_start(body.next_date)
    rule = RecurringRule(
        household_id=user.household_id, day_of_month=body.next_date.day, **body.model_dump()
    )
    db.add(rule)
    db.flush()
    db.refresh(rule)
    audit(
        db,
        user,
        "recurring.created",
        "recurring",
        rule.id,
        f"Added {rule.merchant}: {money(rule.amount, user.currency)} {rule.cadence}",
    )
    db.commit()
    return rule_out(rule)


@router.put("/{rule_id}", response_model=RecurringOut)
def update_rule(
    rule_id: int,
    body: RecurringIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_writer(user)
    rule = get_in_household(db, RecurringRule, user, rule_id, "Recurring payment")
    # Locked against a booking run, which moves next_date on.
    db.refresh(rule, with_for_update={"of": RecurringRule})
    open_account(db, user, body.account_id)
    check_category(db, user, body.category_id, body.kind)
    if body.next_date != rule.next_date:
        # Only a new date changes the day it belongs to; editing the amount while the 31st
        # sits on the 30th doesn't.
        check_start(body.next_date)
        rule.day_of_month = body.next_date.day
    for field, value in body.model_dump().items():
        setattr(rule, field, value)
    db.flush()
    db.refresh(rule)
    state = "Paused" if not rule.active else "Updated"
    audit(db, user, "recurring.updated", "recurring", rule.id, f"{state} {rule.merchant}")
    db.commit()
    return rule_out(rule)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(
    rule_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """Past transactions it created stay."""
    require_writer(user)
    rule = get_in_household(db, RecurringRule, user, rule_id, "Recurring payment")
    audit(db, user, "recurring.deleted", "recurring", rule.id, f"Removed {rule.merchant}")
    db.delete(rule)
    db.commit()


@router.post("/run", response_model=RecurringRun)
def run(
    today: date | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Books every recurring payment that is due. Safe to call repeatedly: each occurrence
    is booked once. The web app calls it when someone signs in."""
    require_writer(user)
    # A caller east of the server may already be on tomorrow, but never further ahead.
    day = min(today or date.today(), date.today() + timedelta(days=1))
    created = run_due(db, user.household_id, day, user.id)
    if created:
        audit(db, user, "recurring.run", "recurring", None, f"Booked {created} recurring payments")
    db.commit()
    return RecurringRun(created=created)
