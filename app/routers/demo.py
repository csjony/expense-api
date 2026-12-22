from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.demo import DEMO_EMAIL
from app.models import User
from app.schemas import Token
from app.security import create_access_token

router = APIRouter(tags=["demo"])


@router.get("/config")
def config() -> dict[str, bool]:
    """Tells the web app whether to offer the one-click demo sign-in."""
    return {"demo": get_settings().expense_demo}


@router.post("/demo/sign-in", response_model=Token)
def demo_sign_in(db: Session = Depends(get_db)) -> Token:
    """One-click sign-in as the demo person. Exists only on the public demo."""
    user = db.scalar(select(User).where(User.email == DEMO_EMAIL))
    if not get_settings().expense_demo or user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return Token(access_token=create_access_token(user.id))
