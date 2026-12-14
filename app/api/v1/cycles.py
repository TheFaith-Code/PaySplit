import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.core.config import settings
from app.db.session import get_db
from app.models import CycleRun, Income, Recipient, RunItem, User
from app.payments import get_provider
from app.payments.base import PaymentProvider, ProviderError
from app.schemas import RunNowIn, RunOut
from app.services import audit, cycle_service, payin_service
from app.services import ledger_service as ledger

router = APIRouter(prefix="/cycles", tags=["cycles"])


@router.post("/run-now", response_model=RunOut)
def run_now(body: RunNowIn, user: User = Depends(verified_user), db: Session = Depends(get_db),
            provider: PaymentProvider = Depends(get_provider)):
    """Trigger a pay cycle immediately (demo/testing). Idempotent per (income, period)."""
    income = db.get(Income, body.income_id)
    if not income or income.user_id != user.id or not income.active:
        raise HTTPException(404, "Income not found")
    if income.amount > settings.max_cycle_kobo:
        raise HTTPException(422, f"income exceeds the verified cycle limit of {settings.max_cycle_kobo} kobo")
    period = body.period or f"{date.today():%Y-%m}"

    existing = db.scalar(select(CycleRun).where(CycleRun.income_id == income.id, CycleRun.period == period))
    if existing:
        cycle_service.execute_run(db, existing, provider)
        db.commit()
        return existing

    # Fund from the collection account. In the sandbox, create a pay-in if none has arrived yet.
    payin = None
    if ledger.balance(db, ledger.collection_account(user.id)) < income.amount:
        if not settings.allow_simulated_payin:
            raise HTTPException(409, "Salary pay-in has not arrived yet. Wait for the pay-in webhook.")
        try:
            account = payin_service.ensure_collection_account(db, user, provider)
        except ProviderError as e:
            raise HTTPException(502, f"Could not create a dedicated account: {e}")
        payin, _ = payin_service.record_payin(db, user, account, income.amount, f"manual-{uuid.uuid4().hex}")

    try:
        run = cycle_service.start_run(db, income, period, amount=income.amount, trigger="manual",
                                     payin_id=payin.id if payin else None)
    except cycle_service.InsufficientFunds as e:
        raise HTTPException(409, str(e))
    if payin:
        payin.run_id = run.id
        if run.payin_id != payin.id:
            payin.status, payin.error = "held", "a split already ran for this period"
        else:
            payin.status = "held" if run.status == "failed" else "processed"
            payin.error = run.error
    cycle_service.execute_run(db, run, provider)
    audit.log_event(db, user.id, "cycle.run_now", run_id=run.id, period=period)
    db.commit()
    return run


@router.get("", response_model=list[RunOut])
def list_runs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(CycleRun).where(CycleRun.user_id == user.id)
                      .order_by(CycleRun.created_at.desc())).all()


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    run = db.get(CycleRun, run_id)
    if not run or run.user_id != user.id:
        raise HTTPException(404, "Run not found")
    return run


@router.get("/{run_id}/receipt")
def get_receipt(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A receipt for one split, with each allocation and its final status."""
    run = db.get(CycleRun, run_id)
    if not run or run.user_id != user.id:
        raise HTTPException(404, "Run not found")
    items = db.scalars(select(RunItem).where(RunItem.run_id == run.id).order_by(RunItem.created_at)).all()
    labels = {r.id: r.label for r in db.scalars(select(Recipient).where(Recipient.user_id == user.id))}
    rows = [{"item_id": i.id, "recipient_id": i.recipient_id, "recipient": labels.get(i.recipient_id, "Removed"),
             "amount": i.amount, "status": i.status, "provider_reference": i.provider_reference,
             "attempts": i.attempts} for i in items]
    sent = sum(i.amount for i in items if i.status == "succeeded")
    return {
        "receipt_number": run.id[:12].upper(),
        "issued_to": user.email,
        "period": run.period,
        "created_at": run.created_at,
        "generated_at": datetime.now(timezone.utc),
        "amount_received": run.amount,
        "total_sent": sent,
        "unallocated": run.unallocated,
        "status": run.status,
        "items": rows,
    }
