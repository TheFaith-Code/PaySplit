from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.db.session import get_db
from app.models import CycleRun, Income, User
from app.payments import get_provider
from app.payments.base import PaymentProvider
from app.schemas import RunNowIn, RunOut
from app.services import cycle_service

router = APIRouter(prefix="/cycles", tags=["cycles"])


@router.post("/run-now", response_model=RunOut)
def run_now(body: RunNowIn, user: User = Depends(verified_user), db: Session = Depends(get_db),
            provider: PaymentProvider = Depends(get_provider)):
    """Trigger a pay cycle immediately (demo/testing). Idempotent per (income, period)."""
    income = db.get(Income, body.income_id)
    if not income or income.user_id != user.id or not income.active:
        raise HTTPException(404, "Income not found")
    run = cycle_service.start_run(db, income, body.period or f"{date.today():%Y-%m}")
    cycle_service.execute_run(db, run, provider)
    db.commit()
    return run


@router.get("", response_model=list[RunOut])
def list_runs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(CycleRun).where(CycleRun.user_id == user.id).order_by(CycleRun.created_at.desc())).all()


@router.get("/{run_id}", response_model=RunOut)
def get_run(run_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    run = db.get(CycleRun, run_id)
    if not run or run.user_id != user.id:
        raise HTTPException(404, "Run not found")
    return run
