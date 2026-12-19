from datetime import date

from fastapi import APIRouter, Depends, Path, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, User
from app.routers.categories import get_own_category
from app.schemas import BudgetIn, BudgetOut

router = APIRouter(prefix="/budgets", tags=["budgets"])

Year = Path(ge=2000, le=2100)
Month = Path(ge=1, le=12)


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
    get_own_category(db, user, category_id)
    first_day = date(year, month, 1)
    stmt = (
        insert(Budget)
        .values(user_id=user.id, category_id=category_id, month=first_day, amount=body.amount)
        .on_conflict_do_update(
            constraint="uq_budget_user_category_month", set_={"amount": body.amount}
        )
    )
    db.execute(stmt)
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
        select(Budget).where(Budget.user_id == user.id, Budget.month == date(year, month, 1))
    ).all()
    return [BudgetOut(category_id=b.category_id, month=b.month, amount=b.amount) for b in budgets]


@router.delete("/{year}/{month}/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(
    category_id: int,
    year: int = Year,
    month: int = Month,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    budget = db.scalar(
        select(Budget).where(
            Budget.user_id == user.id,
            Budget.category_id == category_id,
            Budget.month == date(year, month, 1),
        )
    )
    if budget is not None:
        db.delete(budget)
        db.commit()
