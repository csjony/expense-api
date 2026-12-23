import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, Category, RecurringRule, Transaction, User
from app.routers.categories import get_own_category
from app.routers.recurring import advance
from app.schemas import BudgetIn, BudgetOut, BudgetStatus
from app.scope import audit, money, require_writer

router = APIRouter(prefix="/budgets", tags=["budgets"])

Year = Path(ge=2000, le=2100)
Month = Path(ge=1, le=12)
WARN_AT = 90  # percent of the budget
ZERO = Decimal("0")


@router.put("/{year}/{month}/{category_id}", response_model=BudgetOut)
def set_budget(
    body: BudgetIn,
    category_id: int,
    year: int = Year,
    month: int = Month,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BudgetOut:
    """Creates or replaces the budget for one category in one month.

    It's an upsert, so repeating the same PUT is safe.
    """
    require_writer(user)
    category = get_own_category(db, user, category_id)
    first_day = date(year, month, 1)
    stmt = (
        insert(Budget)
        .values(
            household_id=user.household_id,
            category_id=category_id,
            month=first_day,
            amount=body.amount,
        )
        .on_conflict_do_update(
            constraint="uq_budget_household_category_month", set_={"amount": body.amount}
        )
    )
    db.execute(stmt)
    audit(
        db,
        user,
        "budget.set",
        "budget",
        category_id,
        f"Set {category.name} to {money(body.amount, user.currency)} for {first_day:%B %Y}",
    )
    db.commit()
    return BudgetOut(category_id=category_id, month=first_day, amount=body.amount)


@router.get("/{year}/{month}", response_model=list[BudgetOut])
def list_budgets(
    year: int = Year,
    month: int = Month,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BudgetOut]:
    budgets = db.scalars(
        select(Budget).where(
            Budget.household_id == user.household_id, Budget.month == date(year, month, 1)
        )
    ).all()
    return [BudgetOut(category_id=b.category_id, month=b.month, amount=b.amount) for b in budgets]


def budget_status(
    db: Session, user: User, year: int, month: int, today: date
) -> list[BudgetStatus]:
    start = date(year, month, 1)
    days = calendar.monthrange(year, month)[1]
    end = date(year, month, days)
    # How far through the month we are: a past month is over, a future one hasn't started.
    elapsed = days if today > end else (0 if today < start else today.day)
    # Recurring payments are known in advance, so only day-to-day spending is projected
    # at today's pace; bills still to come this month are added as they are.
    variable: dict[int, Decimal] = {}
    fixed: dict[int, Decimal] = {}
    for category_id, is_recurring, total in db.execute(
        select(
            Transaction.category_id,
            Transaction.recurring_id.is_not(None),
            func.sum(Transaction.amount),
        )
        .where(
            Transaction.household_id == user.household_id,
            Transaction.kind == "expense",
            Transaction.occurred_on.between(start, end),
        )
        .group_by(Transaction.category_id, Transaction.recurring_id.is_not(None))
    ):
        (fixed if is_recurring else variable)[category_id] = total
    pending: dict[int, Decimal] = {}
    for rule in db.scalars(
        select(RecurringRule).where(
            RecurringRule.household_id == user.household_id,
            RecurringRule.active.is_(True),
            RecurringRule.kind == "expense",
            RecurringRule.next_date <= end,
        )
    ).unique():
        day = rule.next_date
        while day <= end:
            if day >= start and day > today:
                pending[rule.category_id] = pending.get(rule.category_id, ZERO) + rule.amount
            day = advance(day, rule.cadence, rule.next_date.day)
    rows = db.execute(
        select(Budget, Category)
        .join(Category, Category.id == Budget.category_id)
        .where(Budget.household_id == user.household_id, Budget.month == start)
        .order_by(Category.name)
    ).all()
    out = []
    for budget, category in rows:
        day_to_day = variable.get(category.id, ZERO)
        used = day_to_day + fixed.get(category.id, ZERO)
        paced = day_to_day if elapsed in (0, days) else day_to_day / elapsed * days
        projected = paced + fixed.get(category.id, ZERO) + pending.get(category.id, ZERO)
        percent = (
            int((used / budget.amount * 100).to_integral_value(ROUND_HALF_UP))
            if budget.amount
            else 0
        )
        if used > budget.amount:
            level = "over"
        elif percent >= WARN_AT or projected > budget.amount:
            level = "warning"
        else:
            level = "ok"
        out.append(
            BudgetStatus(
                category_id=category.id,
                category=category.name,
                color=category.color,
                budget=budget.amount,
                spent=used,
                remaining=budget.amount - used,
                percent=percent,
                projected=projected.quantize(Decimal("0.01")),
                level=level,  # type: ignore[arg-type]
            )
        )
    return out


@router.get("/{year}/{month}/status", response_model=list[BudgetStatus])
def get_status(
    year: int = Year,
    month: int = Month,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BudgetStatus]:
    """Each budget with what's spent, what's left, and where spending will end up at the
    month's end at its current pace. `level` is `warning` from 90% or when the pace runs
    over, and `over` once it's spent."""
    return budget_status(db, user, year, month, date.today())


@router.delete("/{year}/{month}/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(
    category_id: int,
    year: int = Year,
    month: int = Month,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    require_writer(user)
    budget = db.scalar(
        select(Budget).where(
            Budget.household_id == user.household_id,
            Budget.category_id == category_id,
            Budget.month == date(year, month, 1),
        )
    )
    if budget is not None:
        audit(
            db,
            user,
            "budget.removed",
            "budget",
            category_id,
            f"Removed a budget for {budget.month:%B %Y}",
        )
        db.delete(budget)
        db.commit()
