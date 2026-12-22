"""The public demo: one made-up person with four months of spending, and one-click sign-in.

Only active with EXPENSE_DEMO=true. `python -m app.demo` reloads the data; the
container runs it at every start, so the demo resets whenever the free server wakes up.
"""

from datetime import date, timedelta
from decimal import Decimal
from random import Random

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import Budget, Category, Expense, User
from app.security import hash_password

DEMO_EMAIL = "demo@expense.example"

# name, monthly budget, typical spends (description, low, high, times a month)
_CATEGORIES = [
    ("Groceries", 480, [("Supermarket", 35, 95, 6), ("Farmers market", 12, 30, 2)]),
    ("Rent", 1150, [("Rent", 1150, 1150, 1)]),
    ("Transport", 90, [("Monthly train pass", 49, 49, 1), ("Taxi", 14, 32, 1)]),
    ("Eating out", 160, [("Lunch with the team", 14, 24, 3), ("Dinner out", 38, 75, 1)]),
    ("Subscriptions", 45, [("Music streaming", 11, 11, 1), ("Cloud storage", 3, 3, 1)]),
    ("Health", 60, [("Pharmacy", 8, 26, 1), ("Gym", 35, 35, 1)]),
]


def first_of_month(day: date, months_back: int = 0) -> date:
    y, m = day.year, day.month - months_back
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def seed(db: Session, today: date | None = None) -> User:
    """Deletes the demo person and visitors' accounts older than a week, then loads the data."""
    today = today or date.today()
    db.execute(delete(User).where(User.email == DEMO_EMAIL))
    db.execute(delete(User).where(User.created_at < date.today() - timedelta(days=7)))
    user = User(email=DEMO_EMAIL, password_hash=hash_password(Random().randbytes(24).hex()))
    db.add(user)
    db.flush()

    rng = Random(2026)  # the same data every time
    for name, budget, spends in _CATEGORIES:
        category = Category(user_id=user.id, name=name)
        db.add(category)
        db.flush()
        for back in range(4):
            month = first_of_month(today, back)
            # A little over budget on eating out this month, so the report has something to show.
            amount = budget if not (name == "Eating out" and back == 0) else budget - 70
            db.add(Budget(user_id=user.id, category_id=category.id, month=month, amount=amount))
            last_day = today if back == 0 else first_of_month(today, back - 1) - timedelta(days=1)
            for description, low, high, times in spends:
                for _ in range(times):
                    day = month + timedelta(days=rng.randrange((last_day - month).days + 1))
                    cents = rng.randrange(low * 100, high * 100 + 1)
                    db.add(
                        Expense(
                            user_id=user.id,
                            category_id=category.id,
                            amount=Decimal(cents) / 100,
                            spent_on=day,
                            description=description,
                        )
                    )
    db.commit()
    return user


if __name__ == "__main__":
    from app.config import get_settings
    from app.db import SessionLocal

    if not get_settings().expense_demo:
        raise SystemExit("Refusing to load demo data: EXPENSE_DEMO is not set.")
    with SessionLocal() as session:
        seed(session)
    print("Demo data loaded.")
