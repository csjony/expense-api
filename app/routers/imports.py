"""CSV import from a bank export.

Banks disagree on everything: column names, separators (`,` or `;`), decimal commas,
date order, one signed amount column or separate debit and credit columns. The parser
finds the columns by name, reads both number styles, and works out the date order from
the file itself. Re-importing the same file adds nothing: each row has a fingerprint.
"""

import csv
import hashlib
import io
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Category, Transaction, User
from app.routers.transactions import open_account
from app.schemas import ImportResult, ImportRow
from app.scope import audit, require_writer

router = APIRouter(prefix="/imports", tags=["imports"])

MAX_BYTES = 2 * 1024 * 1024
DATE_NAMES = {"date", "booking date", "transaction date", "buchungstag", "datum", "valuta"}
TEXT_NAMES = {"description", "merchant", "payee", "name", "details", "verwendungszweck", "memo"}
AMOUNT_NAMES = {"amount", "betrag", "value", "amount (eur)", "amount eur"}
DEBIT_NAMES = {"debit", "withdrawal", "paid out", "money out", "soll"}
CREDIT_NAMES = {"credit", "deposit", "paid in", "money in", "haben"}

# When a merchant has never been categorised before, a few keywords make a good first guess.
KEYWORDS = {
    "Groceries": ["market", "grocer", "supermarket", "bakery", "organic"],
    "Transport": ["metro", "rail", "taxi", "fuel", "parking", "bike"],
    "Eating out": ["cafe", "café", "restaurant", "pizza", "sushi", "burger", "coffee"],
    "Subscriptions": ["stream", "music", "cloud", "membership", "subscription"],
    "Health": ["pharmacy", "gym", "dental", "clinic"],
    "Salary": ["salary", "payroll", "wages"],
}


def normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def parse_amount(raw: str) -> Decimal | None:
    s = raw.strip().replace(" ", "").replace("€", "").replace("$", "").replace("£", "")
    if not s:
        return None
    negative = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()+")
    if "," in s and "." in s:
        # Whichever separator comes last is the decimal point: 1.234,56 or 1,234.56
        s = (
            s.replace(".", "").replace(",", ".")
            if s.rfind(",") > s.rfind(".")
            else s.replace(",", "")
        )
    elif "," in s:
        s = s.replace(",", ".") if len(s.split(",")[-1]) <= 2 else s.replace(",", "")
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


DATE_FORMATS = {"ymd": "%Y-%m-%d", "dmy": "%d.%m.%Y", "dmy/": "%d/%m/%Y", "mdy/": "%m/%d/%Y"}


def pick_date_format(samples: list[str]) -> str:
    """ISO and dotted dates are unambiguous; for slashes, a first part over 12 means
    day first, a second part over 12 means month first. If nothing decides it, day first."""
    samples = [s.strip() for s in samples if s.strip()]
    iso = sum(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s)) for s in samples)
    dotted = sum(bool(re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}", s)) for s in samples)
    slashed = sum(s.count("/") == 2 for s in samples)
    # A stray bad row shouldn't decide the format: go by what most rows look like.
    if iso and iso >= max(dotted, slashed):
        return "ymd"
    if dotted and dotted >= slashed:
        return "dmy"
    parts = [s.split("/") for s in samples if s.count("/") == 2]
    if any(int(p[1]) > 12 for p in parts if p[1].isdigit()):
        return "mdy/"
    return "dmy/"


def find(headers: list[str], names: set[str]) -> int | None:
    for i, h in enumerate(headers):
        if h.strip().lower() in names:
            return i
    return None


def parse_csv(content: str) -> tuple[str, list[tuple[int, date | None, str, Decimal | None, str]]]:
    """Returns the detected format and (line, date, merchant, signed amount, error) rows."""
    dialect_sep = ";" if content.count(";") > content.count(",") else ","
    reader = list(csv.reader(io.StringIO(content), delimiter=dialect_sep))
    if not reader:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The file is empty")
    headers = reader[0]
    di, ti = find(headers, DATE_NAMES), find(headers, TEXT_NAMES)
    ai, dbi, cri = (
        find(headers, AMOUNT_NAMES),
        find(headers, DEBIT_NAMES),
        find(headers, CREDIT_NAMES),
    )
    if di is None or ti is None or (ai is None and (dbi is None or cri is None)):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Couldn't find the columns. The file needs a date, a description, and either an "
            "amount or debit and credit columns.",
        )
    body = [r for r in reader[1:] if any(cell.strip() for cell in r)]
    fmt = pick_date_format([r[di] for r in body if len(r) > di])
    layout = "one signed amount" if ai is not None else "debit and credit"
    out = []
    for n, row in enumerate(body, start=2):
        try:
            when = datetime.strptime(row[di].strip(), DATE_FORMATS[fmt]).date()
        except (ValueError, IndexError):
            out.append((n, None, "", None, "Unreadable date"))
            continue
        merchant = row[ti].strip()[:80] if len(row) > ti else ""
        if ai is not None:
            amount = parse_amount(row[ai]) if len(row) > ai else None
        else:
            debit = parse_amount(row[dbi]) if len(row) > dbi else None
            credit = parse_amount(row[cri]) if len(row) > cri else None
            amount = credit if credit else (-abs(debit) if debit else None)
        if amount is None or amount == 0:
            out.append((n, when, merchant, None, "No amount"))
            continue
        out.append((n, when, merchant, amount, ""))
    separator = "semicolon" if dialect_sep == ";" else "comma"
    dates = {
        "ymd": "year-month-day",
        "dmy": "day.month.year",
        "dmy/": "day/month/year",
        "mdy/": "month/day/year",
    }[fmt]
    return f"{separator}-separated, {layout} columns, {dates} dates", out


def suggest_category(
    db: Session, user: User, merchant: str, kind: str, categories: list[Category]
) -> Category | None:
    """The category this merchant was given last time, or a keyword guess."""
    previous = db.scalar(
        select(Transaction.category_id)
        .where(
            Transaction.household_id == user.household_id,
            Transaction.category_id.is_not(None),
            Transaction.merchant.ilike(merchant),
        )
        .order_by(Transaction.occurred_on.desc())
        .limit(1)
    )
    by_id = {c.id: c for c in categories}
    if previous in by_id and by_id[previous].kind == kind:
        return by_id[previous]
    text = normalise(merchant)
    by_name = {c.name: c for c in categories if c.kind == kind}
    for name, words in KEYWORDS.items():
        if name in by_name and any(w in text for w in words):
            return by_name[name]
    return None


@router.post("/csv", response_model=ImportResult)
async def import_csv(
    file: UploadFile = File(...),
    account_id: int = Form(...),
    commit: bool = Form(False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ImportResult:
    """Reads a bank CSV. With `commit=false` (the default) it only previews: what each row
    becomes, its suggested category, and which rows are already in the account. With
    `commit=true` it adds the new rows."""
    require_writer(user)
    account = open_account(db, user, account_id)
    raw = await file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is over 2 MB")
    content = raw.decode("utf-8-sig", errors="replace")
    fmt, parsed = parse_csv(content)

    categories = db.scalars(
        select(Category).where(Category.household_id == user.household_id)
    ).all()
    seen: Counter[str] = Counter()
    rows: list[ImportRow] = []
    to_add: list[Transaction] = []
    for line, when, merchant, amount, error in parsed:
        if error or when is None or amount is None:
            rows.append(
                ImportRow(
                    line=line,
                    occurred_on=when,
                    merchant=merchant,
                    amount=None,
                    kind=None,
                    category_id=None,
                    category=None,
                    status="error",
                    error=error,
                )
            )
            continue
        kind = "income" if amount > 0 else "expense"
        base = f"{account.id}|{when}|{amount}|{normalise(merchant)}"
        seen[base] += 1  # two identical coffees on one day are two rows, not a duplicate
        fingerprint = hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()
        exists = db.scalar(
            select(Transaction.id).where(
                Transaction.account_id == account.id, Transaction.import_hash == fingerprint
            )
        )
        category = suggest_category(db, user, merchant, kind, categories)
        rows.append(
            ImportRow(
                line=line,
                occurred_on=when,
                merchant=merchant,
                amount=abs(amount),
                kind=kind,
                category_id=category.id if category else None,
                category=category.name if category else None,
                status="duplicate" if exists else "new",
            )
        )
        if not exists:
            to_add.append(
                Transaction(
                    household_id=user.household_id,
                    account_id=account.id,
                    category_id=category.id if category else None,
                    created_by=user.id,
                    kind=kind,
                    direction=1 if kind == "income" else -1,
                    amount=abs(amount),
                    occurred_on=when,
                    merchant=merchant,
                    import_hash=fingerprint,
                )
            )

    imported = 0
    if commit and to_add:
        db.add_all(to_add)
        imported = len(to_add)
        audit(
            db,
            user,
            "import.csv",
            "account",
            account.id,
            f"Imported {imported} transactions into {account.name} from {file.filename or 'a CSV'}",
        )
        db.commit()
    counts = Counter(r.status for r in rows)
    return ImportResult(
        format=fmt,
        rows=rows,
        new=counts["new"],
        duplicates=counts["duplicate"],
        errors=counts["error"],
        imported=imported,
    )
