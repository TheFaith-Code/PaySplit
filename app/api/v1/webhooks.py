import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models import CollectionAccount, RunItem
from app.services import cycle_service, payin_service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

EVENT_STATUS = {"transfer.success": "success", "transfer.failed": "failed", "transfer.reversed": "reversed"}


def _payin_account_number(data: dict) -> str | None:
    authorization = data.get("authorization") or {}
    dedicated = data.get("dedicated_account") or {}
    metadata = data.get("metadata") or {}
    return (authorization.get("receiver_bank_account_number")
            or dedicated.get("account_number")
            or metadata.get("collection_account_number"))


@router.post("/paystack")
async def paystack_webhook(request: Request, x_paystack_signature: str = Header(default=""),
                           db: Session = Depends(get_db)):
    raw = await request.body()
    if not settings.paystack_secret_key:
        raise HTTPException(401, "Webhook not configured")
    expected = hmac.new(settings.paystack_secret_key.encode(), raw, hashlib.sha512).hexdigest()
    if not hmac.compare_digest(expected, x_paystack_signature):
        raise HTTPException(401, "Bad signature")

    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Bad JSON")

    name = event.get("event")
    data = event.get("data") or {}
    reference = data.get("reference")

    if name == "charge.success" and reference:
        amount = data.get("amount")
        account_number = _payin_account_number(data)
        if not account_number and (data.get("metadata") or {}).get("user_id"):
            account = db.scalar(select(CollectionAccount).where(
                CollectionAccount.user_id == data["metadata"]["user_id"]))
            account_number = account.account_number if account else None
        if isinstance(amount, int) and amount > 0 and account_number:
            from app.payments import get_provider
            payin_service.handle_provider_payin(db, str(account_number), amount, str(reference), get_provider())
            db.commit()
        return {"ok": True}

    status = EVENT_STATUS.get(name)
    if status and reference:
        item = db.scalar(select(RunItem).where(RunItem.provider_reference == reference).with_for_update())
        if item:
            # Signature is valid, but never apply a transfer event for a different amount.
            if data.get("amount") not in (None, item.amount):
                log.warning("webhook amount mismatch for %s: got %s, expected %s",
                            reference, data.get("amount"), item.amount)
            else:
                cycle_service.apply_result(db, item, status, error=event.get("event"))
                db.commit()
    return {"ok": True}  # always 200 so the provider does not retry unknown events
