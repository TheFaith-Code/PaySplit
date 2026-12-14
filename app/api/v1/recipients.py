from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.db.session import get_db
from app.models import Recipient, Rule, User
from app.payments import get_provider
from app.payments.base import PaymentProvider, ProviderError
from app.schemas import RecipientIn, RecipientOut, RecipientUpdateIn
from app.services import audit

router = APIRouter(prefix="/recipients", tags=["recipients"])


def _owned(db: Session, user: User, recipient_id: str) -> Recipient:
    rec = db.get(Recipient, recipient_id)
    if not rec or rec.user_id != user.id or not rec.active:
        raise HTTPException(404, "Recipient not found")
    return rec


@router.post("", response_model=RecipientOut, status_code=201)
def create_recipient(body: RecipientIn, user: User = Depends(verified_user), db: Session = Depends(get_db),
                     provider: PaymentProvider = Depends(get_provider)):
    rec = Recipient(user_id=user.id, label=body.label, kind=body.kind)
    if body.kind == "external":
        try:
            rec.account_name = provider.resolve_account(body.account_number, body.bank_code)
            rec.provider_recipient_code = provider.create_recipient(rec.account_name, body.account_number, body.bank_code)
        except ProviderError as e:
            raise HTTPException(422, f"Account verification failed: {e}")
        rec.bank_code, rec.account_number = body.bank_code, body.account_number
    db.add(rec)
    db.flush()
    audit.log_event(db, user.id, "recipient.created", recipient_id=rec.id, kind=rec.kind)
    db.commit()
    return rec


@router.get("", response_model=list[RecipientOut])
def list_recipients(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Recipient).where(Recipient.user_id == user.id, Recipient.active.is_(True))).all()


@router.get("/{recipient_id}", response_model=RecipientOut)
def get_recipient(recipient_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _owned(db, user, recipient_id)


@router.patch("/{recipient_id}", response_model=RecipientOut)
def update_recipient(recipient_id: str, body: RecipientUpdateIn, user: User = Depends(verified_user),
                     db: Session = Depends(get_db), provider: PaymentProvider = Depends(get_provider)):
    rec = _owned(db, user, recipient_id)
    if body.label is not None:
        rec.label = body.label
    if body.bank_code is not None or body.account_number is not None:
        if rec.kind != "external":
            raise HTTPException(422, "savings recipients do not have bank details")
        if not (body.bank_code and body.account_number):
            raise HTTPException(422, "send both bank_code and account_number to change bank details")
        try:
            rec.account_name = provider.resolve_account(body.account_number, body.bank_code)
            rec.provider_recipient_code = provider.create_recipient(
                rec.account_name, body.account_number, body.bank_code)
        except ProviderError as e:
            raise HTTPException(422, f"Account verification failed: {e}")
        rec.bank_code, rec.account_number = body.bank_code, body.account_number
    audit.log_event(db, user.id, "recipient.updated", recipient_id=rec.id)
    db.commit()
    return rec


@router.delete("/{recipient_id}", status_code=204)
def delete_recipient(recipient_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rec = _owned(db, user, recipient_id)
    if db.scalar(select(Rule.id).where(Rule.recipient_id == rec.id, Rule.active.is_(True))):
        raise HTTPException(409, "Recipient is used by an active rule")
    rec.active = False  # soft delete: ledger history must stay intact
    audit.log_event(db, user.id, "recipient.deleted", recipient_id=rec.id)
    db.commit()
    return Response(status_code=204)
