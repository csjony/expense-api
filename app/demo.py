"""The public demo: a made-up two-person household with a year of money in four accounts.

Only active with EXPENSE_DEMO=true. `python -m app.demo` reloads the data; the container
runs it at every start, so the demo resets whenever the free server wakes up. The data is
generated, not stored, so it always ends today.
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_CEILING, Decimal
from random import Random

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AuditEvent,
    Budget,
    Category,
    Household,
    Invite,
    RecurringRule,
    Transaction,
    User,
)
from app.routers.recurring import run_due
from app.scope import DEMO_EMAIL, DEMO_EMAILS, PARTNER_EMAIL
from app.security import hash_password, new_code, sha256

CATEGORIES = [
    ("Groceries", "expense", "#16a34a", 520),
    ("Housing", "expense", "#2563eb", None),
    ("Transport", "expense", "#0891b2", 110),
    ("Eating out", "expense", "#ea580c", 200),
    ("Subscriptions", "expense", "#7c3aed", 65),
    ("Health", "expense", "#db2777", 90),
    ("Shopping", "expense", "#ca8a04", 250),
    ("Travel", "expense", "#0d9488", 300),
    ("Salary", "income", "#059669", None),
    ("Side income", "income", "#65a30d", None),
]

# merchant, category, account, low, high, times a month
EVERYDAY = [
    ("Fresh Market", "Groceries", "card", 28, 96, 5),
    ("Corner Grocer", "Groceries", "checking", 6, 24, 3),
    ("Organic Basket", "Groceries", "card", 18, 45, 1),
    ("Café Lumen", "Eating out", "card", 4, 9, 4),
    ("Napoli Pizzeria", "Eating out", "card", 24, 48, 1),
    ("Sushi Garden", "Eating out", "card", 32, 70, 1),
    ("Taxi Go", "Transport", "card", 11, 29, 1),
    ("Green Cross Pharmacy", "Health", "checking", 7, 32, 1),
    ("Homeware Store", "Shopping", "card", 15, 85, 1),
    ("Page Turner Books", "Shopping", "card", 12, 30, 0.5),
    ("Farmers market", "Groceries", "cash", 8, 22, 2),
    ("Street food stall", "Eating out", "cash", 5, 12, 1),
]

# merchant, category, account, amount, cadence, day of month, kind
RECURRING = [
    ("Monthly salary · Northwind GmbH", "Salary", "checking", "3850.00", "monthly", 1, "income"),
    ("Rent · Lindenhof Apartments", "Housing", "checking", "1150.00", "monthly", 1, "expense"),
    ("City Metro monthly pass", "Transport", "checking", "49.00", "monthly", 1, "expense"),
    ("FitClub membership", "Health", "checking", "35.00", "monthly", 2, "expense"),
    ("Home internet · Fibrenet", "Housing", "checking", "39.90", "monthly", 15, "expense"),
    ("Mobile plan · Telco", "Subscriptions", "card", "25.00", "monthly", 8, "expense"),
    ("Music streaming", "Subscriptions", "card", "10.99", "monthly", 12, "expense"),
    ("Video streaming", "Subscriptions", "card", "13.99", "monthly", 18, "expense"),
    ("Cloud storage 2 TB", "Subscriptions", "card", "2.99", "monthly", 3, "expense"),
    ("Home insurance · Shield", "Housing", "checking", "142.00", "yearly", 14, "expense"),
]


def first_of_month(day: date, back: int = 0) -> date:
    index = day.year * 12 + day.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def _when(day: date, hour: int = 9) -> datetime:
    return datetime.combine(day, time(hour), tzinfo=UTC)


def clear(db: Session) -> None:
    """Removes the demo household and visitors' households older than a week."""
    old = date.today() - timedelta(days=7)
    stale = select(User.household_id).where((User.email.in_(DEMO_EMAILS)) | (User.created_at < old))
    households = list(db.scalars(stale))
    if households:
        db.execute(delete(User).where(User.household_id.in_(households)))
        db.execute(delete(Household).where(Household.id.in_(households)))


def seed(db: Session, today: date | None = None) -> User:
    today = today or date.today()
    clear(db)
    rng = Random(2026)  # the same story every time, only the dates move

    home = Household(name="Maya & Sam", currency="EUR")
    db.add(home)
    db.flush()
    nobody = hash_password(Random().randbytes(24).hex())  # no one can sign in with a password
    maya = User(
        email=DEMO_EMAIL,
        name="Maya Brooks",
        password_hash=nobody,
        household_id=home.id,
        role="owner",
    )
    sam = User(
        email=PARTNER_EMAIL,
        name="Sam Brooks",
        password_hash=nobody,
        household_id=home.id,
        role="member",
    )
    db.add_all([maya, sam])
    db.add(
        Invite(
            household_id=home.id,
            email="accountant@ledgerly.example",
            role="viewer",
            code_hash=sha256(new_code()),
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    db.flush()

    start = first_of_month(today, 11)
    accounts = {
        "checking": Account(
            household_id=home.id,
            name="Everyday checking",
            kind="checking",
            opening_balance=Decimal("1840.00"),
        ),
        "savings": Account(
            household_id=home.id,
            name="Rainy-day savings",
            kind="savings",
            opening_balance=Decimal("6200.00"),
        ),
        "card": Account(
            household_id=home.id,
            name="Credit card",
            kind="credit_card",
            opening_balance=Decimal("0"),
        ),
        "cash": Account(
            household_id=home.id, name="Cash wallet", kind="cash", opening_balance=Decimal("60.00")
        ),
    }
    db.add_all(accounts.values())
    categories = {
        n: Category(household_id=home.id, name=n, kind=k, color=c) for n, k, c, _ in CATEGORIES
    }
    db.add_all(categories.values())
    db.flush()

    def add(
        account: str,
        category: str | None,
        kind: str,
        amount: Decimal,
        day: date,
        merchant: str,
        who: User,
        **extra,
    ) -> Transaction:
        t = Transaction(
            household_id=home.id,
            account_id=accounts[account].id,
            category_id=categories[category].id if category else None,
            created_by=who.id,
            kind=kind,
            direction=1 if kind == "income" else -1,
            amount=amount,
            occurred_on=day,
            merchant=merchant,
            **extra,
        )
        db.add(t)
        return t

    def transfer(source: str, target: str, amount: Decimal, day: date, note: str) -> None:
        group = str(uuid.UUID(int=rng.getrandbits(128)))
        for acc, other, direction in ((source, target, -1), (target, source, 1)):
            db.add(
                Transaction(
                    household_id=home.id,
                    account_id=accounts[acc].id,
                    created_by=maya.id,
                    kind="transfer",
                    direction=direction,
                    amount=amount,
                    occurred_on=day,
                    merchant=f"Transfer {'to' if direction < 0 else 'from'} {accounts[other].name}",
                    description=note,
                    transfer_group=group,
                )
            )

    # Recurring rules start a year back; booking them uses the app's own scheduler.
    for merchant, category, account, amount, cadence, dom, kind in RECURRING:
        first = start.replace(day=min(dom, 28))
        if cadence == "yearly":
            first = first_of_month(today, 8).replace(day=dom)
        db.add(
            RecurringRule(
                household_id=home.id,
                account_id=accounts[account].id,
                category_id=categories[category].id,
                kind=kind,
                amount=Decimal(amount),
                merchant=merchant,
                cadence=cadence,
                next_date=first,
                day_of_month=first.day,
            )
        )
    db.flush()
    run_due(db, home.id, today, maya.id)

    for back in range(11, -1, -1):
        month = first_of_month(today, back)
        last = today if back == 0 else first_of_month(today, back - 1) - timedelta(days=1)
        span = (last - month).days + 1

        def day_in_month() -> date:
            return month + timedelta(days=rng.randrange(span))  # noqa: B023

        for merchant, category, account, low, high, times in EVERYDAY:
            count = int(times) + (1 if rng.random() < times % 1 else 0)
            # Busier eating out and shopping in December; a little less in January.
            if month.month == 12 and category in ("Shopping", "Eating out"):
                count += 2
            for _ in range(count):
                amount = Decimal(rng.randrange(low * 100, high * 100 + 1)) / 100
                who = sam if rng.random() < 0.35 else maya
                add(account, category, "expense", amount, day_in_month(), merchant, who)
        # Saving what's left over, on the 26th.
        if back > 0 or today.day >= 26:
            transfer(
                "checking", "savings", Decimal("800.00"), month.replace(day=26), "Monthly saving"
            )
        if back in (2, 7):  # some freelance work
            add(
                "checking",
                "Side income",
                "income",
                Decimal("420.00") if back == 2 else Decimal("680.00"),
                month.replace(day=17),
                "Design project · Studio Oak",
                maya,
            )

    # A summer trip and a winter one, the kind of spike the insights should explain.
    for back, items in (
        (
            5,
            [
                ("Sunwing Air", "612.40"),
                ("Harbor Hotel Lisbon", "486.00"),
                ("Tram day passes", "28.00"),
            ],
        ),
        (1, [("Alpine Rail", "164.80"), ("Chalet Edelweiss", "390.00")]),
    ):
        base = first_of_month(today, back) + timedelta(days=12)
        for i, (merchant, amount) in enumerate(items):
            add(
                "card",
                "Travel",
                "expense",
                Decimal(amount),
                base + timedelta(days=i),
                merchant,
                maya,
                tags=["trip"],
            )

    # This month: eating out runs over budget, so the alerts have something real to say.
    for i, (merchant, amount) in enumerate(
        [("Napoli Pizzeria", "52.60"), ("Sushi Garden", "74.20"), ("Café Lumen", "8.40")]
    ):
        day = max(first_of_month(today), today - timedelta(days=i + 1))
        add("card", "Eating out", "expense", Decimal(amount), day, merchant, sam, tags=["friends"])

    # The card is paid off in full on the 5th, and the wallet topped up with what was spent
    # from it, so the balances behave like a real household's.
    db.flush()
    for back in range(10, -1, -1):
        month_start = first_of_month(today, back)
        prev = first_of_month(today, back + 1)
        pay_day = min(month_start.replace(day=5), today)
        for account, merchant_note, step in (("card", "Card repayment", 1), ("cash", "ATM", 10)):
            spent = db.scalar(
                select(func.coalesce(func.sum(Transaction.amount), 0)).where(
                    Transaction.account_id == accounts[account].id,
                    Transaction.kind == "expense",
                    Transaction.occurred_on >= prev,
                    Transaction.occurred_on < month_start,
                )
            )
            if spent:
                amount = (spent / step).to_integral_value(ROUND_CEILING) * step
                source, target = ("checking", account)
                transfer(
                    source,
                    target,
                    amount,
                    pay_day if account == "card" else month_start.replace(day=2),
                    merchant_note,
                )

    # Last month's card statement came in by CSV import.
    prev = first_of_month(today, 1)
    for t in db.scalars(
        select(Transaction).where(
            Transaction.account_id == accounts["card"].id,
            Transaction.occurred_on >= prev,
            Transaction.occurred_on < first_of_month(today),
            Transaction.kind == "expense",
            Transaction.recurring_id.is_(None),
        )
    ):
        t.import_hash = f"demo-{t.id}"

    for category, (_name, _, _, amount) in zip(categories.values(), CATEGORIES, strict=True):
        if amount is None:
            continue
        for back in range(12):
            db.add(
                Budget(
                    household_id=home.id,
                    category_id=category.id,
                    month=first_of_month(today, back),
                    amount=Decimal(amount),
                )
            )

    story = [
        (330, maya, "member.joined", "user", "Maya Brooks created the household"),
        (329, sam, "member.joined", "user", "Sam Brooks joined"),
        (328, maya, "budget.set", "budget", "Set budgets for 8 categories"),
        (30, maya, "import.csv", "account", "Imported last month's statement into Credit card"),
        (6, maya, "invite.created", "invite", "Invited accountant@ledgerly.example as viewer"),
        (2, sam, "transaction.created", "transaction", "Spent €74.20 · Sushi Garden"),
        (1, maya, "recurring.run", "recurring", "Booked this month's recurring payments"),
    ]
    for days_ago, who, action, entity, summary in story:
        db.add(
            AuditEvent(
                household_id=home.id,
                actor_id=who.id,
                action=action,
                entity=entity,
                summary=summary,
                at=_when(today - timedelta(days=days_ago), 9 + days_ago % 8),
            )
        )
    db.commit()
    return maya


if __name__ == "__main__":
    from app.config import get_settings
    from app.db import SessionLocal

    if not get_settings().expense_demo:
        raise SystemExit("Refusing to load demo data: EXPENSE_DEMO is not set.")
    with SessionLocal() as session:
        seed(session)
    print("Demo data loaded.")
