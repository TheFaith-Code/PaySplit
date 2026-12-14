from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import AuditEvent, User

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/events")
def list_events(limit: int = Query(50, ge=1, le=200), user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    """Sensitive actions on this account, newest first. Payloads are redacted by design."""
    rows = db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id)
                      .order_by(AuditEvent.created_at.desc()).limit(limit)).all()
    return [{"id": r.id, "event": r.event, "payload": r.payload, "created_at": r.created_at} for r in rows]
