import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LedgerEntry

SALARY_SOURCE = "external:salary"
PAYIN_SOURCE = "external:payin"


def wallet_account(user_id: str) -> str:
    return f"user:{user_id}:wallet"


def collection_account(user_id: str) -> str:
    return f"user:{user_id}:collection"


def recipient_account(recipient_id: str) -> str:
    return f"recipient:{recipient_id}"


def post(db: Session, *, debit: str, credit: str, amount: int, run_item_id: str | None = None, memo: str = "") -> str:
    """Post one balanced transaction (a debit and a credit of equal amount)."""
    if amount <= 0:
        raise ValueError("ledger amount must be positive")
    txn = uuid.uuid4().hex
    db.add_all([
        LedgerEntry(txn_id=txn, account=debit, direction="debit", amount=amount, run_item_id=run_item_id, memo=memo),
        LedgerEntry(txn_id=txn, account=credit, direction="credit", amount=amount, run_item_id=run_item_id, memo=memo),
    ])
    return txn


def balance(db: Session, account: str) -> int:
    """credits - debits. Balances are always derived, never stored."""
    def total(direction: str) -> int:
        return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.account == account, LedgerEntry.direction == direction)) or 0
    return total("credit") - total("debit")


def balance_at(db: Session, account: str, at) -> int:
    """Balance at the start of a day, for statements."""
    def total(direction: str) -> int:
        return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.account == account, LedgerEntry.direction == direction,
            LedgerEntry.created_at < at)) or 0
    return total("credit") - total("debit")
