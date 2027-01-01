"""Database tables.

Everything a person tracks belongs to a household (the tenant). A household has members
with roles, and every query is scoped to the caller's household, so two households can
never see each other's data.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

ROLES = ("owner", "member", "viewer")
ACCOUNT_KINDS = ("checking", "savings", "credit_card", "cash")
TRANSACTION_KINDS = ("expense", "income", "transfer")
CADENCES = ("weekly", "monthly", "yearly")


class Household(Base):
    __tablename__ = "households"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="RESTRICT"), index=True
    )
    role: Mapped[str] = mapped_column(String(10), default="owner")
    # Tokens carry this number; raising it ends every session the person has.
    session_version: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    household: Mapped[Household] = relationship(lazy="joined")

    __table_args__ = (CheckConstraint(f"role IN {ROLES}", name="ck_user_role"),)

    @property
    def currency(self) -> str:
        return self.household.currency

    @property
    def can_write(self) -> bool:
        return self.role in ("owner", "member")


class Invite(Base):
    """An invitation to join a household, for one email. Joining needs its secret code too;
    only the code's hash is kept."""

    __tablename__ = "invites"
    __table_args__ = (
        UniqueConstraint("household_id", "email", name="uq_invite_household_email"),
        UniqueConstraint("code_hash", name="uq_invite_code"),
        CheckConstraint(f"role IN {ROLES}", name="ck_invite_role"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(254), index=True)
    role: Mapped[str] = mapped_column(String(10), default="member")
    invited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SignInFailure(Base):
    """Recent wrong passwords per email, so guessing can be slowed down."""

    __tablename__ = "sign_in_failures"
    __table_args__ = (Index("ix_sign_in_failures", "email_hash", "at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email_hash: Mapped[str] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("household_id", "name", name="uq_account_household_name"),
        CheckConstraint(f"kind IN {ACCOUNT_KINDS}", name="ck_account_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(12), default="checking")
    # What the account held before the first transaction we know about.
    opening_balance: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=Decimal("0"))
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("household_id", "name", name="uq_category_household_name"),
        CheckConstraint("kind IN ('expense', 'income')", name="ck_category_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(50))
    kind: Mapped[str] = mapped_column(String(8), default="expense")
    color: Mapped[str] = mapped_column(String(7), default="#64748b")


class Transaction(Base):
    """Money in or out of one account.

    Amounts are always positive; `kind` says the direction. A transfer between two accounts
    is two rows (out of one, into the other) sharing a `transfer_group`.
    """

    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transaction_amount_positive"),
        CheckConstraint(f"kind IN {TRANSACTION_KINDS}", name="ck_transaction_kind"),
        CheckConstraint("direction IN (-1, 1)", name="ck_transaction_direction"),
        # The main query: one household's transactions in a date range.
        Index("ix_transactions_household_date", "household_id", "occurred_on"),
        # CSV imports skip rows that were already imported into the same account.
        Index(
            "uq_transactions_account_import_hash",
            "account_id",
            "import_hash",
            unique=True,
            postgresql_where="import_hash IS NOT NULL",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(8), default="expense")
    # -1 takes money out of the account, +1 puts it in. Balances are SUM(direction * amount).
    direction: Mapped[int] = mapped_column(default=-1)
    # Money is NUMERIC, never float, so cents don't drift.
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    occurred_on: Mapped[date] = mapped_column(Date)
    merchant: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(String(200), default="")
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(30)), default=list)
    transfer_group: Mapped[str | None] = mapped_column(String(36), index=True)
    recurring_id: Mapped[int | None] = mapped_column(
        ForeignKey("recurring_rules.id", ondelete="SET NULL")
    )
    import_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    category: Mapped[Category | None] = relationship(lazy="joined")
    account: Mapped[Account] = relationship(lazy="joined")


class Budget(Base):
    """A spending limit for one category in one month."""

    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint(
            "household_id", "category_id", "month", name="uq_budget_household_category_month"
        ),
        CheckConstraint("amount >= 0", name="ck_budget_amount_non_negative"),
        CheckConstraint("extract(day from month) = 1", name="ck_budget_month_first_day"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    # Always the first day of the month, e.g. 2026-12-01.
    month: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))


class RecurringRule(Base):
    """A payment that repeats: rent, salary, subscriptions. Due ones become transactions."""

    __tablename__ = "recurring_rules"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_recurring_amount_positive"),
        CheckConstraint(f"cadence IN {CADENCES}", name="ck_recurring_cadence"),
        CheckConstraint("day_of_month BETWEEN 1 AND 31", name="ck_recurring_day"),
        CheckConstraint("kind IN ('expense', 'income')", name="ck_recurring_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), index=True
    )
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(8), default="expense")
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    merchant: Mapped[str] = mapped_column(String(80))
    cadence: Mapped[str] = mapped_column(String(8), default="monthly")
    next_date: Mapped[date] = mapped_column(Date)
    # The day it belongs to: a rule on the 31st books on April 30th and is back on May 31st.
    day_of_month: Mapped[int]
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    category: Mapped[Category | None] = relationship(lazy="joined")
    account: Mapped[Account] = relationship(lazy="joined")


class AuditEvent(Base):
    """Who changed what, for the household's activity feed. Written in the same transaction
    as the change, so the feed can't miss one."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_household_at", "household_id", "at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    household_id: Mapped[int] = mapped_column(ForeignKey("households.id", ondelete="CASCADE"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(40))
    entity: Mapped[str] = mapped_column(String(20))
    entity_id: Mapped[int | None]
    summary: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    actor: Mapped[User | None] = relationship(lazy="joined")
