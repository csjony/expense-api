from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Account, Category, Household, Invite, User
from app.schemas import Token, UserCreate, UserOut
from app.scope import audit
from app.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

# A new household starts with these, so the app is useful on the first visit.
STARTER_CATEGORIES = [
    ("Groceries", "expense", "#16a34a"),
    ("Housing", "expense", "#2563eb"),
    ("Transport", "expense", "#0891b2"),
    ("Eating out", "expense", "#ea580c"),
    ("Subscriptions", "expense", "#7c3aed"),
    ("Health", "expense", "#db2777"),
    ("Shopping", "expense", "#ca8a04"),
    ("Salary", "income", "#059669"),
]


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, db: Session = Depends(get_db)) -> User:
    """Creates an account. If someone invited this email, it joins their household with the
    invited role; otherwise it gets a new household with a starter account and categories."""
    email = body.email.lower()
    invite = db.scalar(select(Invite).where(Invite.email == email).order_by(Invite.id))
    if invite is not None:
        user = User(
            email=email,
            name=body.name,
            password_hash=hash_password(body.password),
            household_id=invite.household_id,
            role=invite.role,
        )
        db.delete(invite)
    else:
        household = Household(
            name=f"{body.name or email.split('@')[0]}'s household", currency=body.currency
        )
        db.add(household)
        db.flush()
        user = User(
            email=email,
            name=body.name,
            password_hash=hash_password(body.password),
            household_id=household.id,
            role="owner",
        )
        db.add(Account(household_id=household.id, name="Main account", kind="checking"))
        db.add_all(
            Category(household_id=household.id, name=n, kind=k, color=c)
            for n, k, c in STARTER_CATEGORIES
        )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already registered") from None
    audit(db, user, "member.joined", "user", user.id, f"{user.name or user.email} joined")
    db.commit()
    db.refresh(user)
    return user


@router.post("/token", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> Token:
    """OAuth2 password flow: send `username` (your email) and `password` as form fields."""
    user = db.scalar(select(User).where(User.email == form.username.lower()))
    # Same message whether the email or the password is wrong, so emails can't be probed.
    if user is None or not verify_password(form.password, user.password_hash):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return Token(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user
