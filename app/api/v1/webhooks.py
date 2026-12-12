import hashlib
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import RunItem
from app.services import cycle_service

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

EVENT_STATUS = {"transfer.success": "success", "transfer.failed": "failed", "transfer.reversed": "reversed"}


@router.post("/paystack")
async def paystack_webhook(request: Request, x_paystack_signature: str = Header(default=""), db: Session = Depends(get_db)):
    raw = await request.body()
    if not settings.paystack_secret_key:
        raise HTTPException(401, "Webhook not configured")
    expected = hmac.new(settings.paystack_secret_key.encode(), raw, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(expected, x_paystack_signature):
        raise HTTPException(401, "Bad signature")

    event = json.loads(raw)
    status = EVENT_STATUS.get(event.get("event"))
    reference = (event.get("data") or {}).get("reference")
    if status and reference:
        item = db.scalar(select(RunItem).where(RunItem.provider_reference == reference))
        if item:
            cycle_service.apply_result(db, item, status, error=event.get("event"))
            db.commit()
    return {"ok": True}  # always 200 so the provider doesn't retry unknown events
