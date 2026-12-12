from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import LedgerEntry, Recipient, User
from app.schemas import LedgerEntryOut
from app.services import ledger_service as ledger

router = APIRouter(prefix="/ledger", tags=["ledger"])


@router.get("/balances")
def balances(user: User = Depends(current_user), db: Session = Depends(get_db)):
    recs = db.scalars(select(Recipient).where(Recipient.user_id == user.id)).all()
    return {
        "wallet": ledger.balance(db, ledger.wallet_account(user.id)),
        "recipients": [{"recipient_id": r.id, "label": r.label, "total_sent": ledger.balance(db, ledger.recipient_account(r.id))}
                       for r in recs],
    }


@router.get("/entries", response_model=list[LedgerEntryOut])
def entries(limit: int = Query(50, ge=1, le=200), user: User = Depends(current_user), db: Session = Depends(get_db)):
    recs = db.scalars(select(Recipient).where(Recipient.user_id == user.id)).all()
    accounts = [ledger.wallet_account(user.id)] + [ledger.recipient_account(r.id) for r in recs]
    return db.scalars(select(LedgerEntry).where(LedgerEntry.account.in_(accounts))
                      .order_by(LedgerEntry.created_at.desc()).limit(limit)).all()
