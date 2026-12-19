from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Expense, User
from app.routers.categories import get_own_category
from app.schemas import ExpenseIn, ExpenseOut, ExpensePage

router = APIRouter(prefix="/expenses", tags=["expenses"])


def get_own_expense(db: Session, user: User, expense_id: int) -> Expense:
    expense = db.get(Expense, expense_id)
    if expense is None or expense.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Expense not found")
    return expense


@router.get("", response_model=ExpensePage)
def list_expenses(
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    category_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExpensePage:
    """Your expenses, newest first, with optional date and category filters."""
    filters = [Expense.user_id == user.id]
    if date_from:
        filters.append(Expense.spent_on >= date_from)
    if date_to:
        filters.append(Expense.spent_on <= date_to)
    if category_id is not None:
        filters.append(Expense.category_id == category_id)

    total = db.scalar(select(func.count()).select_from(Expense).where(*filters)) or 0
    items = db.scalars(
        select(Expense)
        .where(*filters)
        .order_by(Expense.spent_on.desc(), Expense.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return ExpensePage(
        items=[ExpenseOut.model_validate(e) for e in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED)
def create_expense(
    body: ExpenseIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Expense:
    if body.category_id is not None:
        get_own_category(db, user, body.category_id)
    expense = Expense(user_id=user.id, **body.model_dump())
    db.add(expense)
    db.commit()
    return expense


@router.get("/{expense_id}", response_model=ExpenseOut)
def get_expense(
    expense_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Expense:
    return get_own_expense(db, user, expense_id)


@router.put("/{expense_id}", response_model=ExpenseOut)
def update_expense(
    expense_id: int,
    body: ExpenseIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Expense:
    expense = get_own_expense(db, user, expense_id)
    if body.category_id is not None:
        get_own_category(db, user, body.category_id)
    for field, value in body.model_dump().items():
        setattr(expense, field, value)
    db.commit()
    return expense


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(
    expense_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    db.delete(get_own_expense(db, user, expense_id))
    db.commit()
