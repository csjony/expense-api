from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class UserCreate(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=10, max_length=128)]
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "EUR"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    currency: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class CategoryIn(BaseModel):
    name: Name


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class ExpenseIn(BaseModel):
    amount: Money
    spent_on: date
    category_id: int | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: Decimal
    spent_on: date
    category_id: int | None
    description: str


class ExpensePage(BaseModel):
    items: list[ExpenseOut]
    total: int
    limit: int
    offset: int


class BudgetIn(BaseModel):
    amount: Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class BudgetOut(BaseModel):
    category_id: int
    month: date
    amount: Decimal


class CategorySummary(BaseModel):
    category_id: int | None
    category: str
    spent: Decimal
    budget: Decimal | None
    remaining: Decimal | None


class MonthlyReport(BaseModel):
    month: date
    currency: str
    total_spent: Decimal
    categories: list[CategorySummary]


class TrendPoint(BaseModel):
    month: date
    spent: Decimal
