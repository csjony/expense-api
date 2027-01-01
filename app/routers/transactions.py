import csv
import io
import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Account, Transaction, User
from app.routers.categories import get_own_category
from app.schemas import TransactionIn, TransactionOut, TransactionPage, TransferIn
from app.scope import audit, get_in_household, money, require_writer, transaction_out

router = APIRouter(tags=["transactions"])

SORTS = {
    "newest": (Transaction.occurred_on.desc(), Transaction.id.desc()),
    "oldest": (Transaction.occurred_on.asc(), Transaction.id.asc()),
    "largest": (Transaction.amount.desc(), Transaction.id.desc()),
}


def open_account(db: Session, user: User, account_id: int) -> Account:
    account = get_in_household(db, Account, user, account_id, "Account")
    if account.archived:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{account.name} is archived")
    return account


def filtered(
    user: User,
    account_id: int | None,
    category_id: int | None,
    uncategorised: bool,
    kind: str | None,
    q: str | None,
    date_from: date | None,
    date_to: date | None,
    min_amount: Decimal | None,
    max_amount: Decimal | None,
    tag: str | None,
) -> list:
    filters = [Transaction.household_id == user.household_id]
    if account_id is not None:
        filters.append(Transaction.account_id == account_id)
    if uncategorised:
        filters.append(Transaction.category_id.is_(None))
    elif category_id is not None:
        filters.append(Transaction.category_id == category_id)
    if kind:
        filters.append(Transaction.kind == kind)
    if q:
        # autoescape: a search for "50%" looks for that, not for anything after 50
        filters.append(
            or_(
                Transaction.merchant.icontains(q.strip(), autoescape=True),
                Transaction.description.icontains(q.strip(), autoescape=True),
            )
        )
    if date_from:
        filters.append(Transaction.occurred_on >= date_from)
    if date_to:
        filters.append(Transaction.occurred_on <= date_to)
    if min_amount is not None:
        filters.append(Transaction.amount >= min_amount)
    if max_amount is not None:
        filters.append(Transaction.amount <= max_amount)
    if tag:
        filters.append(Transaction.tags.any(tag))
    return filters


class Filters:
    """The query parameters shared by the list and the CSV export."""

    def __init__(
        self,
        account_id: int | None = None,
        category_id: int | None = None,
        uncategorised: bool = False,
        kind: str | None = Query(None, pattern="^(expense|income|transfer)$"),
        q: str | None = Query(None, max_length=80, description="Search merchant and notes"),
        date_from: date | None = Query(None, alias="from"),
        date_to: date | None = Query(None, alias="to"),
        min_amount: Decimal | None = Query(None, alias="min", ge=0),
        max_amount: Decimal | None = Query(None, alias="max", ge=0),
        tag: str | None = Query(None, max_length=30),
    ):
        self.args = (
            account_id,
            category_id,
            uncategorised,
            kind,
            q,
            date_from,
            date_to,
            min_amount,
            max_amount,
            tag,
        )


@router.get("/transactions", response_model=TransactionPage)
def list_transactions(
    f: Filters = Depends(),
    sort: str = Query("newest", pattern="^(newest|oldest|largest)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionPage:
    """Transactions across the household's accounts, with search, filters, sorting and
    totals for everything that matches (not just this page)."""
    filters = filtered(user, *f.args)
    totals = db.execute(
        select(
            func.count(),
            # Transfers move money between the household's own accounts, so they're left out.
            func.coalesce(func.sum(case((Transaction.kind == "income", Transaction.amount))), 0),
            func.coalesce(func.sum(case((Transaction.kind == "expense", Transaction.amount))), 0),
        ).where(*filters)
    ).one()
    stmt: Select = select(Transaction).where(*filters).order_by(*SORTS[sort])
    items = db.scalars(stmt.limit(limit).offset(offset)).unique().all()
    return TransactionPage(
        items=[transaction_out(t) for t in items],
        total=totals[0],
        limit=limit,
        offset=offset,
        sum_in=totals[1],
        sum_out=totals[2],
    )


def plain_cell(text: str) -> str:
    """Spreadsheets run a cell that starts with one of these as a formula. Merchant names
    come from bank files, so a leading quote keeps them text."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@router.get("/transactions/export.csv", response_class=StreamingResponse)
def export_csv(
    f: Filters = Depends(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """The same filters as the list, as a CSV file for a spreadsheet."""
    rows = db.scalars(
        select(Transaction).where(*filtered(user, *f.args)).order_by(*SORTS["oldest"])
    ).unique()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["date", "account", "kind", "amount", "category", "merchant", "notes", "tags"])
    for t in rows:
        writer.writerow(
            [
                t.occurred_on.isoformat(),
                plain_cell(t.account.name),
                t.kind,
                f"{t.direction * t.amount:.2f}",
                plain_cell(t.category.name if t.category else ""),
                plain_cell(t.merchant),
                plain_cell(t.description),
                plain_cell(" ".join(t.tags or [])),
            ]
        )
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="transactions.csv"'},
    )


def check_category(db: Session, user: User, category_id: int | None, kind: str) -> None:
    if category_id is None:
        return
    category = get_own_category(db, user, category_id)
    if category.kind != kind:
        raise HTTPException(422, f"{category.name} is an {category.kind} category")


@router.post("/transactions", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
def create_transaction(
    body: TransactionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TransactionOut:
    require_writer(user)
    open_account(db, user, body.account_id)
    check_category(db, user, body.category_id, body.kind)
    t = Transaction(
        household_id=user.household_id,
        created_by=user.id,
        direction=1 if body.kind == "income" else -1,
        **body.model_dump(),
    )
    db.add(t)
    db.flush()
    db.refresh(t)
    verb = "Received" if body.kind == "income" else "Spent"
    audit(
        db,
        user,
        "transaction.created",
        "transaction",
        t.id,
        f"{verb} {money(t.amount, user.currency)} · {t.merchant or t.account.name}",
    )
    db.commit()
    return transaction_out(t)


@router.get("/transactions/{transaction_id}", response_model=TransactionOut)
def get_transaction(
    transaction_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TransactionOut:
    return transaction_out(get_in_household(db, Transaction, user, transaction_id, "Transaction"))


@router.put("/transactions/{transaction_id}", response_model=TransactionOut)
def update_transaction(
    transaction_id: int,
    body: TransactionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionOut:
    require_writer(user)
    t = get_in_household(db, Transaction, user, transaction_id, "Transaction")
    if t.kind == "transfer":
        raise HTTPException(status.HTTP_409_CONFLICT, "Delete a transfer and add it again")
    open_account(db, user, body.account_id)
    check_category(db, user, body.category_id, body.kind)
    before = {"amount": str(t.amount), "category_id": t.category_id, "merchant": t.merchant}
    for field, value in body.model_dump().items():
        setattr(t, field, value)
    t.direction = 1 if body.kind == "income" else -1
    db.flush()
    db.refresh(t)
    audit(
        db,
        user,
        "transaction.updated",
        "transaction",
        t.id,
        f"Edited {t.merchant or 'a transaction'} ({money(t.amount, user.currency)})",
        {"before": before},
    )
    db.commit()
    return transaction_out(t)


@router.delete("/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(
    transaction_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """Deleting one side of a transfer deletes both, so balances always add up."""
    require_writer(user)
    t = get_in_household(db, Transaction, user, transaction_id, "Transaction")
    rows = (
        db.scalars(
            select(Transaction).where(
                Transaction.household_id == user.household_id,
                Transaction.transfer_group == t.transfer_group,
            )
        ).all()
        if t.transfer_group
        else [t]
    )
    audit(
        db,
        user,
        "transaction.deleted",
        "transaction",
        t.id,
        f"Deleted {t.merchant or t.kind} ({money(t.amount, user.currency)}, {t.occurred_on})",
    )
    for row in rows:
        db.delete(row)
    db.commit()


@router.post("/transfers", response_model=list[TransactionOut], status_code=status.HTTP_201_CREATED)
def create_transfer(
    body: TransferIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[TransactionOut]:
    """Moves money between two of the household's accounts: two rows, one transaction."""
    require_writer(user)
    if body.from_account_id == body.to_account_id:
        raise HTTPException(422, "Pick two different accounts")
    source = open_account(db, user, body.from_account_id)
    target = open_account(db, user, body.to_account_id)
    group = str(uuid.uuid4())
    rows = [
        Transaction(
            household_id=user.household_id,
            created_by=user.id,
            account_id=account.id,
            kind="transfer",
            direction=direction,
            amount=body.amount,
            occurred_on=body.occurred_on,
            merchant=f"Transfer {'to' if direction == -1 else 'from'} {other.name}",
            description=body.description,
            transfer_group=group,
        )
        for account, other, direction in ((source, target, -1), (target, source, 1))
    ]
    db.add_all(rows)
    db.flush()
    for row in rows:
        db.refresh(row)
    audit(
        db,
        user,
        "transfer.created",
        "transaction",
        rows[0].id,
        f"Moved {money(body.amount, user.currency)} from {source.name} to {target.name}",
    )
    db.commit()
    return [transaction_out(r) for r in rows]
