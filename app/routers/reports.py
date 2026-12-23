import calendar
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, Category, RecurringRule, Transaction, User
from app.routers.accounts import accounts_with_balances
from app.routers.budgets import budget_status
from app.routers.recurring import rule_out
from app.schemas import (
    Alert,
    CashflowPoint,
    CategoryChange,
    CategorySummary,
    DailyPoint,
    Insights,
    MerchantTotal,
    MonthlyReport,
    Overview,
    TrendPoint,
)
from app.scope import money, transaction_out

router = APIRouter(prefix="/reports", tags=["reports"])
ZERO = Decimal("0")


def month_bounds(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    return start, end


def months_back(day: date, n: int) -> date:
    index = day.year * 12 + day.month - 1 - n
    return date(index // 12, index % 12 + 1, 1)


def totals(db: Session, household_id: int, start: date, end: date) -> tuple[Decimal, Decimal]:
    """Income and spending between two dates. Transfers move money, so they count as neither."""
    row = db.execute(
        select(
            func.coalesce(func.sum(Transaction.amount).filter(Transaction.kind == "income"), 0),
            func.coalesce(func.sum(Transaction.amount).filter(Transaction.kind == "expense"), 0),
        ).where(
            Transaction.household_id == household_id,
            Transaction.occurred_on >= start,
            Transaction.occurred_on < end,
        )
    ).one()
    return row[0], row[1]


def savings_rate(income: Decimal, spent: Decimal) -> Decimal | None:
    return ((income - spent) / income * 100).quantize(Decimal("0.1")) if income else None


@router.get("/monthly", response_model=MonthlyReport)
def monthly_report(
    year: int = Query(ge=2000, le=2100),
    month: int = Query(ge=1, le=12),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MonthlyReport:
    """Spending per category for one month, next to that month's budgets."""
    start, end = month_bounds(year, month)
    # GROUP BY in the database: one row per category, however many transactions there are.
    spent = dict(
        db.execute(
            select(Transaction.category_id, func.sum(Transaction.amount))
            .where(
                Transaction.household_id == user.household_id,
                Transaction.kind == "expense",
                Transaction.occurred_on >= start,
                Transaction.occurred_on < end,
            )
            .group_by(Transaction.category_id)
        ).all()
    )
    budgets = {
        b.category_id: b.amount
        for b in db.scalars(
            select(Budget).where(Budget.household_id == user.household_id, Budget.month == start)
        )
    }
    categories = {
        c.id: c
        for c in db.scalars(select(Category).where(Category.household_id == user.household_id))
    }
    rows = []
    for category_id in sorted(set(spent) | set(budgets), key=lambda c: -(spent.get(c) or 0)):
        amount = spent.get(category_id, ZERO)
        budget = budgets.get(category_id)
        category = categories.get(category_id)
        rows.append(
            CategorySummary(
                category_id=category_id,
                category=category.name if category else "Uncategorised",
                color=category.color if category else "#94a3b8",
                spent=amount,
                budget=budget,
                remaining=None if budget is None else budget - amount,
            )
        )
    income, total_spent = totals(db, user.household_id, start, end)
    return MonthlyReport(
        month=start,
        currency=user.currency,
        total_spent=total_spent,
        total_income=income,
        categories=rows,
    )


CASHFLOW_SQL = text(
    """
    SELECT gs.month::date AS month,
           COALESCE(SUM(t.amount) FILTER (WHERE t.kind = 'income'), 0) AS income,
           COALESCE(SUM(t.amount) FILTER (WHERE t.kind = 'expense'), 0) AS spent
    FROM generate_series(
        date_trunc('month', CAST(:start AS date)),
        date_trunc('month', CAST(:end AS date)),
        interval '1 month'
    ) AS gs(month)
    LEFT JOIN transactions t
        ON t.household_id = :household_id
       AND t.occurred_on >= gs.month
       AND t.occurred_on < gs.month + interval '1 month'
    GROUP BY gs.month
    ORDER BY gs.month
    """
)


def cashflow_rows(db: Session, household_id: int, months: int, until: date):
    end = until.replace(day=1)
    start = months_back(end, months - 1)
    return db.execute(
        CASHFLOW_SQL, {"start": start, "end": end, "household_id": household_id}
    ).all()


@router.get("/cashflow", response_model=list[CashflowPoint])
def cashflow(
    months: int = Query(12, ge=1, le=36),
    until: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[CashflowPoint]:
    """Income, spending and the difference per month. Months with nothing show zeros
    (generate_series fills the gaps that a plain GROUP BY would skip)."""
    return [
        CashflowPoint(month=r.month, income=r.income, spent=r.spent, net=r.income - r.spent)
        for r in cashflow_rows(db, user.household_id, months, until or date.today())
    ]


@router.get("/trend", response_model=list[TrendPoint])
def spending_trend(
    months: int = Query(6, ge=1, le=24),
    until: date | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TrendPoint]:
    """Total spent per month for the last N months."""
    return [
        TrendPoint(month=r.month, spent=r.spent)
        for r in cashflow_rows(db, user.household_id, months, until or date.today())
    ]


def recurring_monthly(db: Session, household_id: int) -> Decimal:
    rules = db.scalars(
        select(RecurringRule).where(
            RecurringRule.household_id == household_id,
            RecurringRule.active.is_(True),
            RecurringRule.kind == "expense",
        )
    ).unique()
    return sum((rule_out(r).monthly for r in rules), ZERO)


@router.get("/insights", response_model=Insights)
def insights(
    year: int | None = Query(None, ge=2000, le=2100),
    month: int | None = Query(None, ge=1, le=12),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Insights:
    """What changed this month: biggest merchants, categories that went up or down against
    last month, spending day by day against last month, and the largest payments."""
    today = date.today()
    year, month = year or today.year, month or today.month
    start, end = month_bounds(year, month)
    prev_start = months_back(start, 1)
    hid = user.household_id
    expense = [Transaction.household_id == hid, Transaction.kind == "expense"]

    merchants = db.execute(
        select(Transaction.merchant, func.sum(Transaction.amount), func.count())
        .where(*expense, Transaction.occurred_on >= start, Transaction.occurred_on < end)
        .group_by(Transaction.merchant)
        .order_by(func.sum(Transaction.amount).desc())
        .limit(8)
    ).all()

    def by_category(a: date, b: date) -> dict[int | None, Decimal]:
        return dict(
            db.execute(
                select(Transaction.category_id, func.sum(Transaction.amount))
                .where(*expense, Transaction.occurred_on >= a, Transaction.occurred_on < b)
                .group_by(Transaction.category_id)
            ).all()
        )

    now, before = by_category(start, end), by_category(prev_start, start)
    categories = {c.id: c for c in db.scalars(select(Category).where(Category.household_id == hid))}
    changes = sorted(
        (
            CategoryChange(
                category=categories[c].name if c in categories else "Uncategorised",
                color=categories[c].color if c in categories else "#94a3b8",
                this_month=now.get(c, ZERO),
                last_month=before.get(c, ZERO),
                change=now.get(c, ZERO) - before.get(c, ZERO),
            )
            for c in set(now) | set(before)
            if now.get(c, ZERO) != before.get(c, ZERO)
        ),
        key=lambda x: -abs(x.change),
    )

    def daily(a: date, b: date) -> dict[int, Decimal]:
        return {
            int(d): v
            for d, v in db.execute(
                select(func.extract("day", Transaction.occurred_on), func.sum(Transaction.amount))
                .where(*expense, Transaction.occurred_on >= a, Transaction.occurred_on < b)
                .group_by(func.extract("day", Transaction.occurred_on))
            ).all()
        }

    this_days, last_days = daily(start, end), daily(prev_start, start)
    days_in_month = calendar.monthrange(year, month)[1]
    last_month_days = (start - timedelta(days=1)).day
    current_day = days_in_month if end <= today else (today.day if start <= today else 0)
    running_now = running_last = ZERO
    points = []
    for d in range(1, days_in_month + 1):
        running_now += this_days.get(d, ZERO)
        if d <= last_month_days:
            running_last += last_days.get(d, ZERO)
        points.append(
            DailyPoint(
                day=d, this_month=running_now if d <= current_day else None, last_month=running_last
            )
        )

    largest = db.scalars(
        select(Transaction)
        .where(*expense, Transaction.occurred_on >= start, Transaction.occurred_on < end)
        .order_by(Transaction.amount.desc())
        .limit(5)
    ).unique()
    income, spent = totals(db, hid, start, end)
    return Insights(
        month=start,
        top_merchants=[
            MerchantTotal(merchant=m or "(no merchant)", total=t, count=c) for m, t, c in merchants
        ],
        category_changes=changes[:8],
        daily=points,
        largest=[transaction_out(t) for t in largest],
        savings_rate=savings_rate(income, spent),
        average_daily_spend=(spent / current_day).quantize(Decimal("0.01"))
        if current_day
        else ZERO,
        recurring_monthly=recurring_monthly(db, hid),
    )


@router.get("/overview", response_model=Overview)
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Overview:
    """Everything the dashboard shows, in one request."""
    today = date.today()
    start, end = month_bounds(today.year, today.month)
    hid = user.household_id
    income, spent = totals(db, hid, start, end)
    prev_start = months_back(start, 1)
    # Last month up to the same day, so the comparison is fair mid-month.
    _, last_spent = totals(
        db, hid, prev_start, min(prev_start + (today - start) + timedelta(days=1), start)
    )
    accounts = accounts_with_balances(db, user, today)

    alerts: list[Alert] = []
    for b in budget_status(db, user, today.year, today.month, today):
        if b.level == "over":
            alerts.append(
                Alert(
                    level="over",
                    message=f"{b.category} is {money(-b.remaining, user.currency)} over budget",
                )
            )
        elif b.level == "warning":
            alerts.append(
                Alert(
                    level="warning",
                    message=f"{b.category} is at {b.percent}% of its budget, heading for "
                    f"{money(b.projected, user.currency)} of {money(b.budget, user.currency)}",
                )
            )
    for a in accounts:
        if a.kind != "credit_card" and not a.archived and a.balance < 0:
            alerts.append(Alert(level="over", message=f"{a.name} is overdrawn"))

    upcoming = db.scalars(
        select(RecurringRule)
        .where(
            RecurringRule.household_id == hid,
            RecurringRule.active.is_(True),
            RecurringRule.next_date <= today + timedelta(days=30),
        )
        .order_by(RecurringRule.next_date)
        .limit(6)
    ).unique()
    recent = db.scalars(
        select(Transaction)
        .where(Transaction.household_id == hid)
        .order_by(Transaction.occurred_on.desc(), Transaction.id.desc())
        .limit(8)
    ).unique()
    return Overview(
        currency=user.currency,
        net_worth=sum((a.balance for a in accounts if not a.archived), ZERO),
        month_income=income,
        month_spent=spent,
        last_month_spent=last_spent,
        savings_rate=savings_rate(income, spent),
        alerts=alerts,
        upcoming=[rule_out(r) for r in upcoming],
        recent=[transaction_out(t) for t in recent],
        accounts=accounts,
    )
