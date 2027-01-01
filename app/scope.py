"""Tenant scoping, permissions and the activity log, shared by every router.

The rule throughout: a row from another household looks exactly like a missing one
(404, no hint that it exists), and viewers can read but never change anything.
"""

from typing import Any, TypeVar

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AuditEvent, Transaction, User
from app.schemas import TransactionOut

T = TypeVar("T")

DEMO_EMAIL = "maya@spendwise.example"
PARTNER_EMAIL = "sam@spendwise.example"
DEMO_EMAILS = (DEMO_EMAIL, PARTNER_EMAIL)


def get_in_household(db: Session, model: type[T], user: User, item_id: int, label: str) -> T:
    item = db.get(model, item_id)
    if item is None or item.household_id != user.household_id:  # type: ignore[attr-defined]
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{label} not found")
    return item


def require_writer(user: User) -> None:
    if not user.can_write:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Viewers can't change anything")


def require_owner(user: User) -> None:
    if user.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a household owner can do that")


def not_in_demo(user: User) -> None:
    """The public demo signs everyone in as the same two people, so nobody may lock them out."""
    if get_settings().expense_demo and user.email in DEMO_EMAILS:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "The demo's two people are shared, so this is switched off"
        )


def audit(
    db: Session,
    user: User,
    action: str,
    entity: str,
    entity_id: int | None,
    summary: str,
    data: dict[str, Any] | None = None,
) -> None:
    """Adds an activity entry to the current transaction; it commits with the change."""
    db.add(
        AuditEvent(
            household_id=user.household_id,
            actor_id=user.id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            summary=summary,
            data=data or {},
        )
    )


SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£", "AUD": "A$", "CAD": "C$", "NZD": "NZ$"}


def money(amount: Any, currency: str) -> str:
    """For the activity log and alerts: €1,234.56, or the code for other currencies."""
    sign = "-" if amount < 0 else ""
    symbol = SYMBOLS.get(currency)
    figure = f"{abs(amount):,.2f}"
    return f"{sign}{symbol}{figure}" if symbol else f"{sign}{currency} {figure}"


def transaction_out(t: Transaction) -> TransactionOut:
    return TransactionOut(
        id=t.id,
        account_id=t.account_id,
        account=t.account.name,
        kind=t.kind,  # type: ignore[arg-type]
        direction=t.direction,
        amount=t.amount,
        occurred_on=t.occurred_on,
        category_id=t.category_id,
        category=t.category.name if t.category else None,
        category_color=t.category.color if t.category else None,
        merchant=t.merchant,
        description=t.description,
        tags=list(t.tags or []),
        transfer_group=t.transfer_group,
        recurring=t.recurring_id is not None,
        imported=t.import_hash is not None,
    )
