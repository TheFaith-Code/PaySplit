import json

from sqlalchemy.orm import Session

from app.models import AuditEvent


def log_event(db: Session, user_id: str | None, event: str, **payload) -> None:
    db.add(AuditEvent(user_id=user_id, event=event, payload=json.dumps(payload, default=str)))
