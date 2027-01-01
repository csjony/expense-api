from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Account, Category, Household, Invite, SignInFailure, User
from app.schemas import PasswordChange, Token, UserCreate, UserOut
from app.scope import audit, not_in_demo
from app.security import (
    create_access_token,
    hash_password,
    sha256,
    verify_nobody,
    verify_password,
)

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


# Wrong passwords for one email before sign-in pauses for it, and for how long.
MAX_FAILURES = 10
FAILURE_WINDOW = timedelta(minutes=15)


def new_household(db: Session, name: str, currency: str) -> Household:
    """An empty household with a starter account and categories."""
    household = Household(name=name, currency=currency)
    db.add(household)
    db.flush()
    db.add(Account(household_id=household.id, name="Main account", kind="checking"))
    db.add_all(
        Category(household_id=household.id, name=n, kind=k, color=c)
        for n, k, c in STARTER_CATEGORIES
    )
    return household


def use_invite(db: Session, code: str, email: str) -> tuple[int, str]:
    """Spends an invitation: the household it opens and the role it gives."""
    # Locked, so one invitation can't be used twice at the same moment.
    invite = db.scalar(select(Invite).where(Invite.code_hash == sha256(code)).with_for_update())
    if invite is None or invite.email != email or invite.expires_at <= datetime.now(UTC):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "That invitation isn't valid for this email, or it has expired",
        )
    db.delete(invite)
    return invite.household_id, invite.role


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: UserCreate, db: Session = Depends(get_db)) -> User:
    """Creates an account with its own household, or, with the code from an invitation sent
    to this email, joins the household that sent it. The email alone is never enough:
    nothing here has checked that it belongs to the person typing it."""
    email = body.email.lower()
    if body.invite_code:
        household_id, role = use_invite(db, body.invite_code, email)
    else:
        name = f"{body.name or email.split('@')[0]}'s household"[:80]
        household_id, role = new_household(db, name, body.currency).id, "owner"
    user = User(
        email=email,
        name=body.name,
        password_hash=hash_password(body.password),
        household_id=household_id,
        role=role,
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
    """OAuth2 password flow: send `username` (your email) and `password` as form fields.

    After 10 wrong passwords in 15 minutes, sign-in for that email pauses, whether or not it
    has an account. The count is in the database, so every copy of the app shares it."""
    email = form.username.strip().lower()
    key, now = sha256(email), datetime.now(UTC)
    recent = (SignInFailure.email_hash == key, SignInFailure.at > now - FAILURE_WINDOW)
    failures, oldest = db.execute(
        select(func.count(), func.min(SignInFailure.at)).where(*recent)
    ).one()
    if failures >= MAX_FAILURES:
        wait = max(1, int((oldest + FAILURE_WINDOW - now).total_seconds()))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many wrong passwords. Try again in a few minutes.",
            headers={"Retry-After": str(wait)},
        )
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_nobody(form.password)
    # Same message whether the email or the password is wrong, so emails can't be probed.
    if user is None or not verify_password(form.password, user.password_hash):
        db.execute(delete(SignInFailure).where(SignInFailure.at <= now - FAILURE_WINDOW))
        db.add(SignInFailure(email_hash=key))
        db.commit()
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    db.execute(delete(SignInFailure).where(SignInFailure.email_hash == key))
    db.commit()
    return Token(access_token=create_access_token(user.id, user.session_version))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.put("/password", response_model=Token)
def change_password(
    body: PasswordChange, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Token:
    """Changes the password and ends every other session. Answers with a fresh token."""
    not_in_demo(user)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "That isn't your current password")
    user.password_hash = hash_password(body.new_password)
    user.session_version = User.session_version + 1
    db.commit()
    db.refresh(user)
    return Token(access_token=create_access_token(user.id, user.session_version))


@router.post("/sign-out-everywhere", status_code=status.HTTP_204_NO_CONTENT)
def sign_out_everywhere(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """Ends every session, this one included: tokens already handed out stop working."""
    not_in_demo(user)
    user.session_version = User.session_version + 1
    db.commit()
