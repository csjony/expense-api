from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Household, Invite, Transaction, User
from app.routers.auth import new_household, use_invite
from app.schemas import (
    HouseholdDetail,
    HouseholdOut,
    HouseholdUpdate,
    InviteIn,
    InviteOut,
    JoinIn,
    MemberOut,
    NewInvite,
    RoleIn,
    UserOut,
)
from app.scope import audit, get_in_household, not_in_demo, require_owner
from app.security import new_code, sha256

router = APIRouter(prefix="/household", tags=["household"])

INVITE_LASTS = timedelta(days=7)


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


@router.post("/invites", response_model=NewInvite, status_code=status.HTTP_201_CREATED)
def invite(body: InviteIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Invites an email. The answer holds a code, this once: whoever has that email and the
    code joins the household, with a new account or an old one. Inviting the same email
    again replaces the old code."""
    require_owner(user)
    email = body.email.lower()
    here = select(User.id).where(User.email == email, User.household_id == user.household_id)
    if db.scalar(here) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "They are already in this household")
    code, now = new_code(), datetime.now(UTC)
    fresh = {
        "role": body.role,
        "invited_by": user.id,
        "code_hash": sha256(code),
        "created_at": now,
        "expires_at": now + INVITE_LASTS,
    }
    item = db.scalars(
        insert(Invite)
        .values(household_id=user.household_id, email=email, **fresh)
        .on_conflict_do_update(constraint="uq_invite_household_email", set_=fresh)
        .returning(Invite),
        execution_options={"populate_existing": True},
    ).one()
    audit(db, user, "invite.created", "invite", item.id, f"Invited {email} as {body.role}")
    db.commit()
    return NewInvite(**InviteOut.model_validate(item).model_dump(), code=code)


@router.post("/join", response_model=UserOut)
def join(body: JoinIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Uses an invitation with an account that already exists. People belong to one household,
    so this leaves the current one; one with money in it and nobody else isn't dropped."""
    not_in_demo(user)
    _lock_members(db, user)
    others = db.scalar(
        select(func.count()).where(User.household_id == user.household_id, User.id != user.id)
    )
    if others:
        _keep_an_owner(db, user)
    elif db.scalar(
        select(Transaction.id).where(Transaction.household_id == user.household_id).limit(1)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Your own household has transactions in it. Delete them first, or join with another "
            "email",
        )
    household_id, role = use_invite(db, body.invite_code, user.email)
    left = None if others else user.household
    if others:
        audit(db, user, "member.removed", "user", user.id, f"{user.name or user.email} left")
    db.flush()
    user.household_id, user.role = household_id, role
    db.flush()
    if left is not None:
        db.execute(delete(Household).where(Household.id == left.id))
    audit(db, user, "member.joined", "user", user.id, f"{user.name or user.email} joined")
    db.commit()
    db.refresh(user)
    return user


@router.delete("/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_invite(
    invite_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    require_owner(user)
    item = get_in_household(db, Invite, user, invite_id, "Invite")
    audit(db, user, "invite.cancelled", "invite", item.id, f"Cancelled the invite for {item.email}")
    db.delete(item)
    db.commit()


def _lock_members(db: Session, user: User) -> None:
    """One membership change at a time per household. Without this, two owners who demote each
    other at the same moment would each still see the other one, and leave none."""
    db.execute(select(Household.id).where(Household.id == user.household_id).with_for_update())
    db.refresh(user)


def _keep_an_owner(db: Session, member: User) -> None:
    owners = db.scalar(
        select(func.count()).where(User.household_id == member.household_id, User.role == "owner")
    )
    if member.role == "owner" and owners == 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "A household needs at least one owner")


@router.put("/members/{member_id}", response_model=MemberOut)
def change_role(
    member_id: int,
    body: RoleIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _lock_members(db, user)
    require_owner(user)
    member = get_in_household(db, User, user, member_id, "Member")
    db.refresh(member)
    if body.role != "owner":
        _keep_an_owner(db, member)
    member.role = body.role
    audit(db, user, "member.role", "user", member.id, f"{member.email} is now {body.role}")
    db.commit()
    return member


@router.delete("/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    member_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """An owner removes someone, or a member leaves. Access ends with the very next request.
    What they added stays; they keep their sign-in, with a new empty household of their own."""
    _lock_members(db, user)
    if member_id != user.id:
        require_owner(user)
    member = get_in_household(db, User, user, member_id, "Member")
    db.refresh(member)
    not_in_demo(member)
    _keep_an_owner(db, member)
    name = member.name or member.email
    verb = f"{name} left" if member.id == user.id else f"Removed {name}"
    audit(db, user, "member.removed", "user", member.id, verb)
    db.flush()  # the entry belongs to the household they are leaving
    own = new_household(
        db, f"{member.name or member.email.split('@')[0]}'s household"[:80], user.currency
    )
    member.household_id, member.role = own.id, "owner"
    db.commit()
