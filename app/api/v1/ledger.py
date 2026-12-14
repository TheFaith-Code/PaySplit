import csv
import io
from datetime import date, datetime, time

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import LedgerEntry, Recipient, User
from app.schemas import LedgerEntryOut, StatementOut
from app.services import ledger_service as ledger

router = APIRouter(prefix="/ledger", tags=["ledger"])


def _accounts(db: Session, user: User) -> list[str]:
    recs = db.scalars(select(Recipient).where(Recipient.user_id == user.id)).all()
    return ([ledger.wallet_account(user.id), ledger.collection_account(user.id)]
            + [ledger.recipient_account(r.id) for r in recs])


def _day_start(value: date) -> datetime:
    return datetime.combine(value, time.min)


def _day_end(value: date) -> datetime:
    return datetime.combine(value, time.max)


@router.get("/balances")
def balances(user: User = Depends(current_user), db: Session = Depends(get_db)):
    recs = db.scalars(select(Recipient).where(Recipient.user_id == user.id)).all()
    return {
        "wallet": ledger.balance(db, ledger.wallet_account(user.id)),
        "wallet_account": ledger.wallet_account(user.id),
        "collection": ledger.balance(db, ledger.collection_account(user.id)),
        "collection_account": ledger.collection_account(user.id),
        "recipients": [{"recipient_id": r.id, "label": r.label, "kind": r.kind,
                        "account": ledger.recipient_account(r.id),
                        "total_sent": ledger.balance(db, ledger.recipient_account(r.id))}
                       for r in recs],
    }


@router.get("/summary")
def summary(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Reconciliation check: every pay-in credit is still in a collection, wallet or recipient account."""
    accounts = _accounts(db, user)
    wallet = ledger.balance(db, ledger.wallet_account(user.id))
    collection = ledger.balance(db, ledger.collection_account(user.id))
    recipients = sum(ledger.balance(db, ledger.recipient_account(r.id))
                     for r in db.scalars(select(Recipient).where(Recipient.user_id == user.id)).all())
    # Include the old external:salary source so a database with pre-pay-in history still reconciles.
    paid_in = db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
        LedgerEntry.account.in_((ledger.PAYIN_SOURCE, ledger.SALARY_SOURCE)),
        LedgerEntry.direction == "debit")) or 0
    held = wallet + collection + recipients
    return {"total_paid_in": paid_in, "wallet": wallet, "collection": collection,
            "recipients": recipients, "total_held": held, "reconciled": paid_in == held,
            "accounts_checked": len(accounts)}


@router.get("/entries", response_model=list[LedgerEntryOut])
def entries(limit: int = Query(50, ge=1, le=200), start_date: date | None = None, end_date: date | None = None,
            direction: str | None = Query(default=None, pattern="^(debit|credit)$"),
            account: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    accounts = _accounts(db, user)
    stmt = select(LedgerEntry).where(LedgerEntry.account.in_(accounts))
    if start_date:
        stmt = stmt.where(LedgerEntry.created_at >= _day_start(start_date))
    if end_date:
        stmt = stmt.where(LedgerEntry.created_at <= _day_end(end_date))
    if direction:
        stmt = stmt.where(LedgerEntry.direction == direction)
    if account:
        if account not in accounts:
            return []
        stmt = stmt.where(LedgerEntry.account == account)
    return db.scalars(stmt.order_by(LedgerEntry.created_at.desc()).limit(limit)).all()


@router.get("/statement")
def statement(start_date: date | None = None, end_date: date | None = None,
              format: str = Query("json", pattern="^(json|csv)$"),
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A statement across the wallet, collection account and all destinations."""
    accounts = _accounts(db, user)
    stmt = select(LedgerEntry).where(LedgerEntry.account.in_(accounts))
    if start_date:
        stmt = stmt.where(LedgerEntry.created_at >= _day_start(start_date))
    if end_date:
        stmt = stmt.where(LedgerEntry.created_at <= _day_end(end_date))
    rows = db.scalars(stmt.order_by(LedgerEntry.created_at.asc()).limit(5000)).all()

    opening = sum(ledger.balance_at(db, a, _day_start(start_date)) for a in accounts) if start_date else 0
    total_in = sum(r.amount for r in rows if r.direction == "credit")
    total_out = sum(r.amount for r in rows if r.direction == "debit")

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["date", "txn_id", "account", "direction", "amount_kobo", "memo"])
        for r in rows:
            writer.writerow([r.created_at, r.txn_id, r.account, r.direction, r.amount, r.memo])
        name = f"paysplit-statement-{start_date or 'start'}-{end_date or 'now'}.csv"
        return Response(buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return StatementOut(start_date=start_date, end_date=end_date, opening_balance=opening,
                        closing_balance=opening + total_in - total_out, total_in=total_in,
                        total_out=total_out, entries=rows)
