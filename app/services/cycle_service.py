import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.engine.split import RuleSpec, SplitError, compute_split
from app.models import CycleRun, Income, Recipient, Rule, RunItem
from app.payments.base import PaymentProvider, ProviderError, ProviderTimeout
from app.services import audit
from app.services import ledger_service as ledger

log = logging.getLogger(__name__)


def rule_specs(db: Session, user_id: str) -> list[RuleSpec]:
    rules = db.scalars(select(Rule).where(Rule.user_id == user_id, Rule.active.is_(True))).all()
    return [RuleSpec(r.id, r.recipient_id, r.kind, r.value, r.priority) for r in rules]


def _reference(key: str, attempt: int) -> str:
    # Deterministic per (item, attempt): a repeated call can never pay twice,
    # and a failed attempt gets a fresh reference (providers reject reuse).
    return hashlib.sha256(f"{key}:{attempt}".encode()).hexdigest()[:40]


def start_run(db: Session, income: Income, period: str) -> CycleRun:
    """Create the run + items for a period. Idempotent on (income, period)."""
    existing = db.scalar(select(CycleRun).where(CycleRun.income_id == income.id, CycleRun.period == period))
    if existing:
        return existing

    run = CycleRun(user_id=income.user_id, income_id=income.id, period=period, amount=income.amount, status="processing")
    try:
        result = compute_split(income.amount, rule_specs(db, income.user_id))
    except SplitError as e:
        run.status, run.error = "failed", str(e)
        db.add(run)
        db.flush()
        audit.log_event(db, income.user_id, "run.failed", run_id=run.id, error=str(e))
        return run

    run.unallocated = result.unallocated
    db.add(run)
    db.flush()
    ledger.post(db, debit=ledger.SALARY_SOURCE, credit=ledger.wallet_account(income.user_id),
                amount=income.amount, memo=f"salary {period}")
    for a in result.allocations:
        db.add(RunItem(run_id=run.id, rule_id=a.rule_id, recipient_id=a.recipient_id,
                       amount=a.amount, idempotency_key=f"{run.id}:{a.rule_id}"))
    audit.log_event(db, income.user_id, "run.started", run_id=run.id, period=period, items=len(result.allocations))
    db.flush()
    if not result.allocations:
        run.status = "completed"
    return run


def execute_run(db: Session, run: CycleRun, provider: PaymentProvider) -> None:
    if run.status != "processing":
        return
    items = db.scalars(select(RunItem).where(RunItem.run_id == run.id, RunItem.status == "pending")).all()
    for item in items:
        _execute_item(db, run, item, provider)
    refresh_run_status(db, run)


def _execute_item(db: Session, run: CycleRun, item: RunItem, provider: PaymentProvider) -> None:
    recipient = db.get(Recipient, item.recipient_id)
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
        if item.status == "succeeded":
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
        if item.status in ("succeeded", "reversed"):
            return
        item.error = error
        item.status = "failed" if item.attempts >= settings.max_transfer_attempts else "pending"
    audit.log_event(db, run.user_id, f"item.{status}", item_id=item.id, run_id=run.id, error=error)
    db.flush()
    refresh_run_status(db, run)


def refresh_run_status(db: Session, run: CycleRun) -> None:
    statuses = list(db.scalars(select(RunItem.status).where(RunItem.run_id == run.id)))
    if run.status == "failed" and not statuses:
        return
    if any(s in ("pending", "processing") for s in statuses):
        run.status = "processing"
    elif all(s == "succeeded" for s in statuses):
        run.status = "completed"
    elif any(s == "succeeded" for s in statuses):
        run.status = "partial"
    else:
        run.status = "failed"
