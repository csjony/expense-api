from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Invite, User
from app.schemas import (
    HouseholdDetail,
    HouseholdOut,
    HouseholdUpdate,
    InviteIn,
    InviteOut,
    MemberOut,
    RoleIn,
)
from app.scope import audit, get_in_household, require_owner

router = APIRouter(prefix="/household", tags=["household"])


def detail(db: Session, user: User) -> HouseholdDetail:
    members = db.scalars(
        select(User).where(User.household_id == user.household_id).order_by(User.id)
    ).all()
    invites = db.scalars(
        select(Invite).where(Invite.household_id == user.household_id).order_by(Invite.id)
    ).all()
    return HouseholdDetail(
        household=HouseholdOut.model_validate(user.household),
        members=[MemberOut.model_validate(m) for m in members],
        invites=[InviteOut.model_validate(i) for i in invites],
    )


@router.get("", response_model=HouseholdDetail)
def get_household(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The household, its members and pending invites."""
    return detail(db, user)


@router.put("", response_model=HouseholdOut)
def update_household(
    body: HouseholdUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    require_owner(user)
    household = user.household
    household.name, household.currency = body.name, body.currency
    audit(db, user, "household.updated", "household", household.id, f"Renamed to {body.name}")
    db.commit()
    return household


@router.post("/invites", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
def invite(body: InviteIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Invites an email. When that person registers, they join this household."""
    require_owner(user)
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "That email already has an account")
    item = Invite(household_id=user.household_id, email=email, role=body.role, invited_by=user.id)
    db.add(item)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "That email is already invited") from None
    audit(db, user, "invite.created", "invite", item.id, f"Invited {email} as {body.role}")
    db.commit()
    return item


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_invite(
    invite_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    require_owner(user)
    item = get_in_household(db, Invite, user, invite_id, "Invite")
    audit(db, user, "invite.cancelled", "invite", item.id, f"Cancelled the invite for {item.email}")
    db.delete(item)
    db.commit()


def _owners(db: Session, household_id: int) -> int:
    return db.scalar(
        select(func.count()).where(User.household_id == household_id, User.role == "owner")
    )


@router.put("/members/{member_id}", response_model=MemberOut)
def change_role(
    member_id: int,
    body: RoleIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    require_owner(user)
    member = get_in_household(db, User, user, member_id, "Member")
    if member.role == "owner" and body.role != "owner" and _owners(db, user.household_id) == 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "A household needs at least one owner")
    member.role = body.role
    audit(db, user, "member.role", "user", member.id, f"{member.email} is now {body.role}")
    db.commit()
    return member
