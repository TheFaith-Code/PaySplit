import logging
import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import CollectionAccount, CycleRun, Income, PayIn, User
from app.payments.base import PaymentProvider
from app.services import audit, cycle_service, notifications
from app.services import ledger_service as ledger

log = logging.getLogger(__name__)


def get_collection_account(db: Session, user_id: str) -> CollectionAccount | None:
    return db.scalar(select(CollectionAccount).where(CollectionAccount.user_id == user_id,
                                                     CollectionAccount.active.is_(True)))


def ensure_collection_account(db: Session, user: User, provider: PaymentProvider) -> CollectionAccount:
    """Create the dedicated salary account once per user. Raises ProviderError if the sandbox refuses."""
    existing = get_collection_account(db, user.id)
    if existing:
        return existing
    customer_code = provider.create_customer(user.email, user.full_name)
    virtual = provider.create_dedicated_account(customer_code)
    account = CollectionAccount(
        user_id=user.id, provider=settings.payment_provider, customer_code=virtual.customer_code,
        account_number=virtual.account_number, account_name=virtual.account_name,
        bank_name=virtual.bank_name,
    )
    try:
        with db.begin_nested():
            db.add(account)
            db.flush()
    except IntegrityError:
        existing = get_collection_account(db, user.id)
        if existing:
            return existing
        raise
    audit.log_event(db, user.id, "collection_account.created")
    log.info("collection account ending %s created for user %s", account.account_number[-4:], user.id)
    return account


def record_payin(db: Session, user: User, account: CollectionAccount, amount: int,
                 reference: str) -> tuple[PayIn, bool]:
    """Record one pay-in and credit the collection account. The provider reference is the idempotency key."""
    existing = db.scalar(select(PayIn).where(PayIn.provider_reference == reference))
    if existing:
        return existing, False
    payin = PayIn(user_id=user.id, collection_account_id=account.id, provider_reference=reference[:100],
                  amount=amount, status="received")
    try:
        with db.begin_nested():
            db.add(payin)
            db.flush()
    except IntegrityError:
        existing = db.scalar(select(PayIn).where(PayIn.provider_reference == reference))
        if existing:
            return existing, False
        raise
    ledger.post(db, debit=ledger.PAYIN_SOURCE, credit=ledger.collection_account(user.id),
                amount=amount, memo=f"salary pay-in {reference[:40]}")
    audit.log_event(db, user.id, "payin.received", payin_id=payin.id, amount=amount)
    return payin, True


def process_payin(db: Session, payin: PayIn, provider: PaymentProvider) -> CycleRun | None:
    """Split a received pay-in. Safe to call again: a processed pay-in returns its run."""
    if payin.status == "processed":
        return db.get(CycleRun, payin.run_id) if payin.run_id else None
    if payin.status != "received":
        return db.get(CycleRun, payin.run_id) if payin.run_id else None

    user = db.get(User, payin.user_id)
    if not user or user.kyc_status != "verified" or user.kyc_tier < 1:
        payin.status, payin.error = "held", "KYC verification required before a split"
        if user:
            notifications.notify(db, user, "payin.held", "Salary received, split on hold",
                                 "We received your salary, but your identity is not verified yet. "
                                 "The money stays in your collection account.", email=True)
        return None

    income = db.scalar(select(Income).where(Income.user_id == user.id, Income.active.is_(True)).limit(1))
    if not income:
        payin.status, payin.error = "held", "no active income source"
        notifications.notify(db, user, "payin.held", "Salary received, no income source",
                             "We received your salary. Create an income source and rules, then trigger a split.",
                             email=True)
        return None

    received = payin.created_at
    period = f"{received.year:04d}-{received.month:02d}" if hasattr(received, "year") else f"{date.today():%Y-%m}"
    existing = db.scalar(select(CycleRun).where(CycleRun.income_id == income.id, CycleRun.period == period))
    if existing:
        # Never double-run a period. The new money stays safe in the collection account.
        payin.status, payin.error = "held", "a split already ran for this pay period"
        payin.run_id = existing.id
        notifications.notify(db, user, "payin.held", "Extra salary received",
                             f"A split already ran for {period}. This pay-in stays in your collection account.",
                             email=True)
        return existing

    run = cycle_service.start_run(db, income, period, amount=payin.amount, trigger="payin", payin_id=payin.id)
    if run.payin_id != payin.id:
        # A concurrent worker won the race for this period.
        payin.status, payin.error = "held", "a split already ran for this pay period"
        payin.run_id = run.id
        return run
    if run.status == "failed":
        payin.status, payin.error = "held", run.error
        return run
    cycle_service.execute_run(db, run, provider)
    payin.status, payin.run_id = "processed", run.id
    notifications.notify(db, user, "payin.processed", "Salary split started",
                         f"We received {payin.amount} kobo and started the split for {period}.", email=True)
    return run


def simulate_payin(db: Session, user: User, amount: int, provider: PaymentProvider) -> tuple[PayIn, CycleRun | None]:
    """Sandbox helper: credit the dedicated account, then run the split. No real money moves."""
    account = ensure_collection_account(db, user, provider)
    payin, _ = record_payin(db, user, account, amount, f"sim-{uuid.uuid4().hex}")
    return payin, process_payin(db, payin, provider)


def handle_provider_payin(db: Session, account_number: str, amount: int, reference: str,
                          provider: PaymentProvider) -> PayIn | None:
    """A verified Paystack charge.success for a dedicated account number."""
    account = db.scalar(select(CollectionAccount).where(CollectionAccount.account_number == account_number))
    if not account:
        log.warning("pay-in for unknown account %s", account_number)
        return None
    user = db.get(User, account.user_id)
    if not user:
        return None
    payin, created = record_payin(db, user, account, amount, reference)
    if created:
        process_payin(db, payin, provider)
    return payin
