from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.schemas import Token
from app.scope import DEMO_EMAIL, PARTNER_EMAIL
from app.security import create_access_token

router = APIRouter(tags=["demo"])


@router.get("/config")
def config() -> dict[str, bool]:
    """Tells the web app whether to offer the one-click demo sign-in."""
    return {"demo": get_settings().expense_demo}


@router.post("/demo/sign-in", response_model=Token)
def demo_sign_in(
    person: Literal["maya", "sam"] = Query("maya", alias="as"), db: Session = Depends(get_db)
) -> Token:
    """One-click sign-in as one of the demo household. Exists only on the public demo."""
    email = DEMO_EMAIL if person == "maya" else PARTNER_EMAIL
    user = db.scalar(select(User).where(User.email == email))
    if not get_settings().expense_demo or user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return Token(access_token=create_access_token(user.id, user.session_version))
