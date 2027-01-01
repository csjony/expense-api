from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
AnyMoney = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
Role = Literal["owner", "member", "viewer"]
AccountKind = Literal["checking", "savings", "credit_card", "cash"]
FlowKind = Literal["expense", "income"]


# --- auth and household -------------------------------------------------------------


class UserCreate(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=10, max_length=128)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    currency: Currency = "EUR"
    # From an invitation link. Without it, a new household is created.
    invite_code: Annotated[str, Field(max_length=100)] | None = None


class PasswordChange(BaseModel):
    current_password: Annotated[str, Field(max_length=128)]
    new_password: Annotated[str, Field(min_length=10, max_length=128)]


class HouseholdOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    currency: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: Role
    currency: str
    household: HouseholdOut


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class HouseholdUpdate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    currency: Currency


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: Role


class InviteIn(BaseModel):
    email: EmailStr
    role: Role = "member"


class InviteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    role: Role
    created_at: datetime
    expires_at: datetime


class JoinIn(BaseModel):
    invite_code: Annotated[str, Field(min_length=1, max_length=100)]


class NewInvite(InviteOut):
    # Shown this once; the database keeps only its hash.
    code: str


class HouseholdDetail(BaseModel):
    household: HouseholdOut
    members: list[MemberOut]
    invites: list[InviteOut]


class RoleIn(BaseModel):
    role: Role


# --- accounts and categories --------------------------------------------------------


class AccountIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    kind: AccountKind = "checking"
    opening_balance: AnyMoney = Decimal("0")


class AccountUpdate(AccountIn):
    archived: bool = False


class AccountOut(BaseModel):
    id: int
    name: str
    kind: AccountKind
    opening_balance: Decimal
    balance: Decimal
    archived: bool
    transactions: int
    # Balance at the end of each of the last 6 months, oldest first, for sparklines.
    history: list[Decimal]


class CategoryIn(BaseModel):
    name: Name
    kind: FlowKind = "expense"
    color: Color = "#64748b"


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: FlowKind
    color: str


# --- transactions -------------------------------------------------------------------


class TransactionIn(BaseModel):
    account_id: int
    kind: FlowKind = "expense"
    amount: Money
    occurred_on: date
    category_id: int | None = None
    merchant: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    description: Text = ""
    tags: Annotated[list[Tag], Field(max_length=10)] = []


class TransferIn(BaseModel):
    from_account_id: int
    to_account_id: int
    amount: Money
    occurred_on: date
    description: Text = ""


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    account: str
    kind: Literal["expense", "income", "transfer"]
    direction: int
    amount: Decimal
    occurred_on: date
    category_id: int | None
    category: str | None
    category_color: str | None
    merchant: str
    description: str
    tags: list[str]
    transfer_group: str | None
    recurring: bool
    imported: bool


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    limit: int
    offset: int
    sum_in: Decimal
    sum_out: Decimal


# --- budgets, recurring, imports ----------------------------------------------------


class BudgetIn(BaseModel):
    amount: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class BudgetOut(BaseModel):
    category_id: int
    month: date
    amount: Decimal


class BudgetStatus(BaseModel):
    category_id: int
    category: str
    color: str
    budget: Decimal
    spent: Decimal
    remaining: Decimal
    percent: int
    # Where spending ends up at month end if it keeps its pace so far.
    projected: Decimal
    level: Literal["ok", "warning", "over"]


class RecurringIn(BaseModel):
    account_id: int
    category_id: int | None = None
    kind: FlowKind = "expense"
    amount: Money
    merchant: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    cadence: Literal["weekly", "monthly", "yearly"] = "monthly"
    next_date: date
    active: bool = True


class RecurringOut(BaseModel):
    id: int
    account_id: int
    account: str
    category_id: int | None
    category: str | None
    kind: FlowKind
    amount: Decimal
    merchant: str
    cadence: str
    next_date: date
    active: bool
    # What this rule costs (or brings in) per month, whatever its cadence.
    monthly: Decimal


class RecurringRun(BaseModel):
    created: int


class ImportRow(BaseModel):
    line: int
    occurred_on: date | None
    merchant: str
    amount: Decimal | None
    kind: FlowKind | None
    category_id: int | None
    category: str | None
    status: Literal["new", "duplicate", "error"]
    error: str | None = None
    fingerprint: str | None = Field(None, exclude=True)


class ImportResult(BaseModel):
    format: str
    rows: list[ImportRow]
    new: int
    duplicates: int
    errors: int
    imported: int


# --- reports ------------------------------------------------------------------------


class CategorySummary(BaseModel):
    category_id: int | None
    category: str
    color: str
    spent: Decimal
    budget: Decimal | None
    remaining: Decimal | None


class MonthlyReport(BaseModel):
    month: date
    currency: str
    total_spent: Decimal
    total_income: Decimal
    categories: list[CategorySummary]


class TrendPoint(BaseModel):
    month: date
    spent: Decimal


class CashflowPoint(BaseModel):
    month: date
    income: Decimal
    spent: Decimal
    net: Decimal


class MerchantTotal(BaseModel):
    merchant: str
    total: Decimal
    count: int


class CategoryChange(BaseModel):
    category: str
    color: str
    this_month: Decimal
    last_month: Decimal
    change: Decimal


class DailyPoint(BaseModel):
    day: int
    this_month: Decimal | None
    last_month: Decimal


class Insights(BaseModel):
    month: date
    top_merchants: list[MerchantTotal]
    category_changes: list[CategoryChange]
    daily: list[DailyPoint]
    largest: list[TransactionOut]
    savings_rate: Decimal | None
    average_daily_spend: Decimal
    recurring_monthly: Decimal


class Alert(BaseModel):
    level: Literal["warning", "over", "info"]
    message: str


class Overview(BaseModel):
    currency: str
    net_worth: Decimal
    month_income: Decimal
    month_spent: Decimal
    last_month_spent: Decimal
    savings_rate: Decimal | None
    alerts: list[Alert]
    upcoming: list[RecurringOut]
    recent: list[TransactionOut]
    accounts: list[AccountOut]


class ActivityOut(BaseModel):
    id: int
    at: datetime
    actor: str | None
    action: str
    entity: str
    entity_id: int | None
    summary: str


class ActivityPage(BaseModel):
    items: list[ActivityOut]
    total: int
