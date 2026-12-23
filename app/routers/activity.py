from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import AuditEvent, User
from app.schemas import ActivityOut, ActivityPage

router = APIRouter(prefix="/activity", tags=["activity"])


@router.get("", response_model=ActivityPage)
def activity(
    entity: str | None = Query(None, max_length=20),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActivityPage:
    """Who changed what in the household, newest first."""
    filters = [AuditEvent.household_id == user.household_id]
    if entity:
        filters.append(AuditEvent.entity == entity)
    total = db.scalar(select(func.count()).select_from(AuditEvent).where(*filters)) or 0
    events = db.scalars(
        select(AuditEvent)
        .where(*filters)
        .order_by(AuditEvent.at.desc(), AuditEvent.id.desc())
        .limit(limit)
        .offset(offset)
    ).unique()
    return ActivityPage(
        items=[
            ActivityOut(
                id=e.id,
                at=e.at,
                actor=(e.actor.name or e.actor.email) if e.actor else None,
                action=e.action,
                entity=e.entity,
                entity_id=e.entity_id,
                summary=e.summary,
            )
            for e in events
        ],
        total=total,
    )
