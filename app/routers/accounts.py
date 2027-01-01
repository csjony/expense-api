from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Account, RecurringRule, User
from app.schemas import AccountIn, AccountOut, AccountUpdate
from app.scope import audit, get_in_household, require_writer

router = APIRouter(prefix="/accounts", tags=["accounts"])

# Current balance, transaction count and month-end balances for the last 6 months, for every
# account of a household, in one query. Balance = opening balance + SUM(direction * amount).
BALANCES_SQL = text(
    """
    WITH months AS (
        SELECT (date_trunc('month', CAST(:today AS date)) - make_interval(months => n)
                + interval '1 month' - interval '1 day')::date AS month_end, n
        FROM generate_series(0, 5) AS n
    )
    SELECT a.id,
           a.opening_balance + COALESCE(SUM(t.direction * t.amount), 0) AS balance,
           COUNT(t.id) AS transactions,
           ARRAY(
               SELECT a.opening_balance + COALESCE(SUM(t2.direction * t2.amount), 0)
               FROM months m
               LEFT JOIN transactions t2 ON t2.account_id = a.id AND t2.occurred_on <= m.month_end
               GROUP BY m.n
               ORDER BY m.n DESC
           ) AS history
    FROM accounts a
    LEFT JOIN transactions t ON t.account_id = a.id
    WHERE a.household_id = :household_id
    GROUP BY a.id
    """
)


def accounts_with_balances(db: Session, user: User, today: date | None = None) -> list[AccountOut]:
    rows = {
        r.id: r
        for r in db.execute(
            BALANCES_SQL, {"household_id": user.household_id, "today": today or date.today()}
        )
    }
    accounts = db.scalars(
        select(Account)
        .where(Account.household_id == user.household_id)
        .order_by(Account.archived, Account.id)
    ).all()
    return [
        AccountOut(
            id=a.id,
            name=a.name,
            kind=a.kind,  # type: ignore[arg-type]
            opening_balance=a.opening_balance,
            balance=rows[a.id].balance if a.id in rows else a.opening_balance,
            archived=a.archived,
            transactions=rows[a.id].transactions if a.id in rows else 0,
            history=[Decimal(v) for v in rows[a.id].history] if a.id in rows else [],
        )
        for a in accounts
    ]


@router.get("", response_model=list[AccountOut])
def list_accounts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Every account with its current balance and the last 6 month-end balances."""
    return accounts_with_balances(db, user)


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(
    body: AccountIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    require_writer(user)
    account = Account(household_id=user.household_id, **body.model_dump())
    db.add(account)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You already have an account called that"
        ) from None
    audit(db, user, "account.created", "account", account.id, f"Opened {account.name}")
    db.commit()
    return next(a for a in accounts_with_balances(db, user) if a.id == account.id)


@router.put("/{account_id}", response_model=AccountOut)
def update_account(
    account_id: int,
    body: AccountUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Renames, changes the opening balance, or archives (hides from forms; history stays)."""
    require_writer(user)
    account = get_in_household(db, Account, user, account_id, "Account")
    if body.archived and not account.archived:
        rules = db.scalar(
            select(func.count()).where(
                RecurringRule.account_id == account.id, RecurringRule.active.is_(True)
            )
        )
        if rules:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"Recurring payments still use {account.name}: move or pause them first ({rules})",
            )
    for field, value in body.model_dump().items():
        setattr(account, field, value)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You already have an account called that"
        ) from None
    audit(db, user, "account.updated", "account", account.id, f"Updated {account.name}")
    db.commit()
    return next(a for a in accounts_with_balances(db, user) if a.id == account.id)
