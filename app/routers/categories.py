from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, Category, RecurringRule, Transaction, User
from app.schemas import CategoryIn, CategoryOut
from app.scope import audit, get_in_household, require_writer

router = APIRouter(prefix="/categories", tags=["categories"])


def get_own_category(db: Session, user: User, category_id: int) -> Category:
    return get_in_household(db, Category, user, category_id, "Category")


@router.get("", response_model=list[CategoryOut])
def list_categories(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.scalars(
        select(Category)
        .where(Category.household_id == user.household_id)
        .order_by(Category.kind, Category.name)
    ).all()


@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    body: CategoryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    require_writer(user)
    category = Category(household_id=user.household_id, **body.model_dump())
    db.add(category)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have that category") from None
    audit(db, user, "category.created", "category", category.id, f"Added category {body.name}")
    db.commit()
    return category


@router.put("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    body: CategoryIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_writer(user)
    category = get_own_category(db, user, category_id)
    if body.kind != category.kind and db.scalar(
        select(
            or_(
                *(
                    select(model.id).where(model.category_id == category.id).exists()
                    for model in (Transaction, RecurringRule, Budget)
                )
            )
        )
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{category.name} is in use as an {category.kind} category. Add a new one instead",
        )
    for field, value in body.model_dump().items():
        setattr(category, field, value)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have that category") from None
    audit(db, user, "category.updated", "category", category.id, f"Updated category {body.name}")
    db.commit()
    return category


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """Transactions in the category stay; they become uncategorised (ON DELETE SET NULL)."""
    require_writer(user)
    category = get_own_category(db, user, category_id)
    audit(db, user, "category.deleted", "category", category.id, f"Removed {category.name}")
    db.delete(category)
    db.commit()
