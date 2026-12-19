from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, Category, Expense, User
from app.schemas import CategorySummary, MonthlyReport, TrendPoint

router = APIRouter(prefix="/reports", tags=["reports"])


def month_bounds(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    return start, end


@router.get("/monthly", response_model=MonthlyReport)
def monthly_report(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MonthlyReport:
    """Spending per category for one month, next to that month's budgets."""
    start, end = month_bounds(year, month)

    # GROUP BY in the database: one row per category, however many expenses there are.
    spent_rows = db.execute(
        select(Expense.category_id, func.sum(Expense.amount))
        .where(Expense.user_id == user.id, Expense.spent_on >= start, Expense.spent_on < end)
        .group_by(Expense.category_id)
    ).all()
    spent = {category_id: total for category_id, total in spent_rows}

    budgets = {
        b.category_id: b.amount
        for b in db.scalars(select(Budget).where(Budget.user_id == user.id, Budget.month == start))
    }
    names = {c.id: c.name for c in db.scalars(select(Category).where(Category.user_id == user.id))}

    rows = []
    # Every category that has spending or a budget this month.
    for category_id in sorted(set(spent) | set(budgets), key=lambda c: (c is None, c or 0)):
        amount = spent.get(category_id, Decimal("0"))
        budget = budgets.get(category_id)
        rows.append(
            CategorySummary(
                category_id=category_id,
                category=names.get(category_id, "Uncategorised"),
                spent=amount,
                budget=budget,
                remaining=None if budget is None else budget - amount,
            )
        )

    return MonthlyReport(
        month=start,
        currency=user.currency,
        total_spent=sum((r.spent for r in rows), Decimal("0")),
        categories=rows,
    )


TREND_SQL = text(
    """
    SELECT gs.month::date AS month, COALESCE(SUM(e.amount), 0) AS spent
    FROM generate_series(
        date_trunc('month', CAST(:start AS date)),
        date_trunc('month', CAST(:end AS date)),
        interval '1 month'
    ) AS gs(month)
    LEFT JOIN expenses e
        ON e.user_id = :user_id
       AND e.spent_on >= gs.month
       AND e.spent_on < gs.month + interval '1 month'
    GROUP BY gs.month
    ORDER BY gs.month
    """
)


@router.get("/trend", response_model=list[TrendPoint])
def spending_trend(
    months: int = Query(6, ge=1, le=24),
    until: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TrendPoint]:
    """Total spent per month for the last N months. Months with no spending show 0
    (generate_series fills the gaps, which a plain GROUP BY would skip)."""
    end = (until or date.today()).replace(day=1)
    start_month_index = end.year * 12 + end.month - 1 - (months - 1)
    start = date(start_month_index // 12, start_month_index % 12 + 1, 1)
    rows = db.execute(TREND_SQL, {"start": start, "end": end, "user_id": user.id}).all()
    return [TrendPoint(month=r.month, spent=r.spent) for r in rows]
