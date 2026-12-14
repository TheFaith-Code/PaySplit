import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.engine.split import RuleSpec, SplitError, compute_split
from app.models import CycleRun, Income, Recipient, Rule, RunItem, User
from app.payments.base import PaymentProvider, ProviderError, ProviderTimeout
from app.services import audit, notifications
from app.services import ledger_service as ledger

log = logging.getLogger(__name__)


class InsufficientFunds(Exception):
    """The collection account does not hold enough money for this run yet."""


def rule_specs(db: Session, user_id: str) -> list[RuleSpec]:
    rules = db.scalars(select(Rule).where(Rule.user_id == user_id, Rule.active.is_(True))).all()
    return [RuleSpec(r.id, r.recipient_id, r.kind, r.value, r.priority) for r in rules]


def check_limits(result, amount: int) -> None:
    """Tier 1 limits. Unverified users (tier 0) never reach a split."""
    if amount > settings.max_cycle_kobo:
        raise SplitError(f"cycle amount {amount} exceeds the verified limit of {settings.max_cycle_kobo} kobo")
    for allocation in result.allocations:
        if allocation.amount > settings.max_transfer_kobo:
            raise SplitError(
                f"transfer {allocation.amount} exceeds the verified per-transfer limit of "
                f"{settings.max_transfer_kobo} kobo")


def _reference(key: str, attempt: int) -> str:
    # Deterministic per (item, attempt): a repeated call can never pay twice,
    # and a failed attempt gets a fresh reference only after the old one is verified failed.
    return hashlib.sha256(f"{key}:{attempt}".encode()).hexdigest()[:40]


def _insert_run(db: Session, run: CycleRun) -> tuple[CycleRun, bool]:
    """Insert once. A concurrent worker that loses the unique race gets the existing run."""
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
        return run, True
    except IntegrityError:
        existing = db.scalar(select(CycleRun).where(CycleRun.income_id == run.income_id,
                                                    CycleRun.period == run.period))
        if existing:
            return existing, False
        raise


def start_run(db: Session, income: Income, period: str, *, amount: int | None = None,
              trigger: str = "schedule", payin_id: str | None = None) -> CycleRun:
    """Create the run + items for a period. Idempotent on (income, period)."""
    existing = db.scalar(select(CycleRun).where(CycleRun.income_id == income.id, CycleRun.period == period))
    if existing:
        return existing

    amount = income.amount if amount is None else amount
    collection = ledger.collection_account(income.user_id)
    if ledger.balance(db, collection) < amount:
        raise InsufficientFunds("collection account does not hold enough money for this run")

    run = CycleRun(user_id=income.user_id, income_id=income.id, period=period, amount=amount,
                   status="processing", trigger=trigger, payin_id=payin_id)
    try:
        result = compute_split(amount, rule_specs(db, income.user_id))
        check_limits(result, amount)
    except SplitError as e:
        run.status, run.error = "failed", str(e)
        run, _ = _insert_run(db, run)
        audit.log_event(db, income.user_id, "run.failed", run_id=run.id, error=str(e))
        _maybe_notify(db, run)
        return run

    run, inserted = _insert_run(db, run)
    if not inserted:
        return run

    run.unallocated = result.unallocated
    ledger.post(db, debit=collection, credit=ledger.wallet_account(income.user_id),
                amount=amount, memo=f"salary {period} ({trigger})")
    for a in result.allocations:
        db.add(RunItem(run_id=run.id, rule_id=a.rule_id, recipient_id=a.recipient_id,
                       amount=a.amount, idempotency_key=f"{run.id}:{a.rule_id}"))
    audit.log_event(db, income.user_id, "run.started", run_id=run.id, period=period,
                    items=len(result.allocations), trigger=trigger)
    db.flush()
    if not result.allocations:
        run.status = "completed"
        _maybe_notify(db, run)
    return run


def execute_run(db: Session, run: CycleRun, provider: PaymentProvider) -> None:
    if run.status != "processing":
        return
    # Claim items one at a time; another process cannot take the same row.
    items = db.scalars(select(RunItem).where(RunItem.run_id == run.id,
                                             RunItem.status.in_(("pending", "processing")))
                       .with_for_update(skip_locked=True)).all()
    for item in items:
        if item.status == "processing":
            _reconcile(db, item, provider)
            if item.status != "pending":
                # settled, reversed, failed for good, or still with the provider
                continue
        _execute_item(db, run, item, provider)
    refresh_run_status(db, run)
    _maybe_notify(db, run)


def _reconcile(db: Session, item: RunItem, provider: PaymentProvider) -> None:
    """For an unknown outcome, ask the provider before any retry."""
    if not item.provider_reference:
        item.status = "pending"
        return
    try:
        res = provider.verify_transfer(item.provider_reference)
    except ProviderTimeout:
        return  # still unknown, keep it in processing
    except ProviderError as e:
        log.warning("could not verify %s: %s", item.provider_reference, e)
        return
    apply_result(db, item, res.status, res.error)


def _execute_item(db: Session, run: CycleRun, item: RunItem, provider: PaymentProvider) -> None:
    recipient = db.get(Recipient, item.recipient_id)
    if not recipient or not recipient.active:
        apply_result(db, item, "failed", "recipient is no longer active")
        return
    item.attempts += 1
    item.status = "processing"
    item.provider_reference = _reference(item.idempotency_key, item.attempts)
    if recipient.kind == "savings":  # internal pot: ledger only, no provider call
        apply_result(db, item, "success")
        return
    try:
        res = provider.transfer(reference=item.provider_reference, amount=item.amount,
                                recipient_code=recipient.provider_recipient_code, reason=f"PaySplit {run.period}")
        apply_result(db, item, res.status, res.error)
    except ProviderTimeout:
        apply_result(db, item, "pending")  # outcome unknown: stay in 'processing', webhook decides
    except ProviderError as e:
        apply_result(db, item, "failed", str(e))


def apply_result(db: Session, item: RunItem, status: str, error: str | None = None) -> None:
    """Single place where a transfer outcome changes state + ledger. Safe to call twice (webhooks repeat)."""
    run = db.get(CycleRun, item.run_id)
    if status == "success":
        if item.status in ("succeeded", "reversed"):
            return
        item.status, item.error = "succeeded", None
        ledger.post(db, debit=ledger.wallet_account(run.user_id), credit=ledger.recipient_account(item.recipient_id),
                    amount=item.amount, run_item_id=item.id, memo=f"{run.period} split")
    elif status == "pending":
        if item.status != "succeeded":
            item.status = "processing"
    elif status == "reversed":
        if item.status == "reversed":
            return
        if item.status == "succeeded":
            ledger.post(db, debit=ledger.recipient_account(item.recipient_id), credit=ledger.wallet_account(run.user_id),
                        amount=item.amount, run_item_id=item.id, memo=f"{run.period} reversal")
        item.status = "reversed"
    else:  # failed
        if item.status in ("succeeded", "reversed", "failed"):
            return
        item.error = error
        if item.attempts >= settings.max_transfer_attempts:
            item.status = "failed"
        else:
            item.status = "pending"
    audit.log_event(db, run.user_id, f"item.{status}", item_id=item.id, run_id=run.id, error=error)
    db.flush()
    refresh_run_status(db, run)
    if item.status == "failed":
        user = db.get(User, run.user_id)
        if user:
            notifications.notify(db, user, "transfer.failed", "A transfer failed",
                                 f"Run {run.period}: we could not send {item.amount} kobo after "
                                 f"{item.attempts} tries. The money stays in your wallet. ({error or 'unknown error'})",
                                 email=True)
    _maybe_notify(db, run)


def refresh_run_status(db: Session, run: CycleRun) -> None:
    statuses = list(db.scalars(select(RunItem.status).where(RunItem.run_id == run.id)))
    if run.status == "failed" and not statuses:
        return
    if any(s in ("pending", "processing") for s in statuses):
        run.status = "processing"
    elif all(s == "succeeded" for s in statuses):
        run.status = "completed"
    elif any(s in ("succeeded", "reversed") for s in statuses):
        run.status = "partial"
    else:
        run.status = "failed"


def _maybe_notify(db: Session, run: CycleRun) -> None:
    if run.notified or run.status not in ("completed", "partial", "failed"):
        return
    user = db.get(User, run.user_id)
    if not user:
        return
    run.notified = True
    title = {"completed": "Salary split completed",
             "partial": "Salary split finished with issues",
             "failed": "Salary split failed"}[run.status]
    notifications.notify(db, user, f"run.{run.status}", title,
                         f"Run {run.id} for {run.period}: {run.status}. "
                         f"Amount {run.amount} kobo, unallocated {run.unallocated} kobo."
                         + (f" Error: {run.error}" if run.error else ""),
                         email=True)
