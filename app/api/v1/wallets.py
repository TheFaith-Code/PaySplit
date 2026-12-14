from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.db.session import get_db
from app.models import Recipient, Rule, User
from app.schemas import WalletIn, WalletOut, WalletUpdateIn
from app.services import audit
from app.services import ledger_service as ledger

router = APIRouter(prefix="/wallets", tags=["wallets"])
"""A wallet is an internal savings pot: a recipient with kind=savings."""


def _wallet(db: Session, user: User, wallet_id: str) -> Recipient:
    row = db.get(Recipient, wallet_id)
    if not row or row.user_id != user.id or row.kind != "savings" or not row.active:
        raise HTTPException(404, "Wallet not found")
    return row


def _out(db: Session, row: Recipient) -> WalletOut:
    balance = ledger.balance(db, ledger.recipient_account(row.id))
    return WalletOut(id=row.id, label=row.label, balance=balance, total_in=balance)


@router.post("", response_model=WalletOut, status_code=201)
def create_wallet(body: WalletIn, user: User = Depends(verified_user), db: Session = Depends(get_db)):
    row = Recipient(user_id=user.id, label=body.label, kind="savings")
    db.add(row)
    db.flush()
    audit.log_event(db, user.id, "wallet.created", wallet_id=row.id)
    db.commit()
    return _out(db, row)


@router.get("", response_model=list[WalletOut])
def list_wallets(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Recipient).where(Recipient.user_id == user.id, Recipient.kind == "savings",
                                              Recipient.active.is_(True))).all()
    return [_out(db, row) for row in rows]


@router.get("/{wallet_id}", response_model=WalletOut)
def get_wallet(wallet_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _out(db, _wallet(db, user, wallet_id))


@router.patch("/{wallet_id}", response_model=WalletOut)
def update_wallet(wallet_id: str, body: WalletUpdateIn, user: User = Depends(verified_user),
                  db: Session = Depends(get_db)):
    row = _wallet(db, user, wallet_id)
    row.label = body.label
    audit.log_event(db, user.id, "wallet.updated", wallet_id=row.id)
    db.commit()
    return _out(db, row)


@router.delete("/{wallet_id}", status_code=204)
def delete_wallet(wallet_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = _wallet(db, user, wallet_id)
    if db.scalar(select(Rule.id).where(Rule.recipient_id == row.id, Rule.active.is_(True))):
        raise HTTPException(409, "Wallet is used by an active rule")
    row.active = False
    audit.log_event(db, user.id, "wallet.deleted", wallet_id=row.id)
    db.commit()
    return Response(status_code=204)
