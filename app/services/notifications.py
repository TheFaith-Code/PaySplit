from sqlalchemy.orm import Session

from app.models import Notification, User
from app.services.email import send_email


def notify(db: Session, user: User, event_type: str, title: str, body: str, email: bool = False) -> Notification:
    """Store an in-app notification and optionally send a transactional email.

    Emails are sent in a background thread after this row is flushed. If the caller
    rolls back, the email may already be out; callers send notifications only for
    events that are final (verified, paid, failed).
    """
    row = Notification(user_id=user.id, type=event_type, title=title, body=body)
    db.add(row)
    db.flush()
    if email:
        send_email(user.email, title, body)
    return row
