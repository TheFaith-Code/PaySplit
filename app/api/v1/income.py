import logging
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user, verified_user
from app.core.config import settings
from app.db.session import get_db
from app.engine.split import SplitError, compute_split
from app.models import Income, User
from app.payments import get_provider
from app.payments.base import PaymentProvider, ProviderError
from app.schemas import CollectionAccountOut, IncomeIn, IncomeOut, IncomeUpdateIn, PayInIn, PayInResultOut
from app.services import audit, cycle_service, payin_service
from app.services.schedule import first_pay_date

log = logging.getLogger(__name__)

router = APIRouter(prefix="/income", tags=["income"])


@router.post("", response_model=IncomeOut, status_code=201)
def create_income(body: IncomeIn, user: User = Depends(verified_user), db: Session = Depends(get_db),
                  provider: PaymentProvider = Depends(get_provider)):
    inc = Income(user_id=user.id, amount=body.amount, pay_day=body.pay_day,
                 next_run_date=first_pay_date(body.pay_day, body.start_date or date.today()))
    db.add(inc)
    db.flush()
    try:
        # The dedicated account is required for real salary pay-ins. A sandbox outage
        # must not stop the user from saving their rules, so log it and carry on.
        payin_service.ensure_collection_account(db, user, provider)
    except ProviderError as e:
        log.warning("could not create collection account for %s: %s", user.id, e)
    audit.log_event(db, user.id, "income.created", income_id=inc.id, amount=body.amount)
    db.commit()
    return inc


@router.get("", response_model=list[IncomeOut])
def list_income(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Income).where(Income.user_id == user.id, Income.active.is_(True))).all()


@router.get("/collection-account", response_model=CollectionAccountOut)
def get_collection_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    account = payin_service.get_collection_account(db, user.id)
    if not account:
        raise HTTPException(404, "No collection account yet. Create one first.")
    return account


@router.post("/collection-account", response_model=CollectionAccountOut, status_code=201)
def create_collection_account(user: User = Depends(verified_user), db: Session = Depends(get_db),
                              provider: PaymentProvider = Depends(get_provider)):
    try:
        account = payin_service.ensure_collection_account(db, user, provider)
    except ProviderError as e:
        raise HTTPException(502, f"Could not create a dedicated account: {e}")
    db.commit()
    return account


@router.post("/pay-in", response_model=PayInResultOut, status_code=201)
def simulate_pay_in(body: PayInIn, user: User = Depends(verified_user), db: Session = Depends(get_db),
                    provider: PaymentProvider = Depends(get_provider)):
    """Sandbox pay-in: credit the dedicated account and run the split now. No real money moves."""
    if not settings.allow_simulated_payin:
        raise HTTPException(403, "Simulated pay-ins are disabled")
    try:
        payin, run = payin_service.simulate_payin(db, user, body.amount, provider)
    except ProviderError as e:
        raise HTTPException(502, f"Pay-in provider error: {e}")
    except cycle_service.InsufficientFunds as e:
        raise HTTPException(409, str(e))
    audit.log_event(db, user.id, "payin.simulated", payin_id=payin.id, amount=body.amount)
    db.commit()
    return PayInResultOut(payin=payin, run=run)


@router.get("/{income_id}", response_model=IncomeOut)
def get_income(income_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = db.get(Income, income_id)
    if not inc or inc.user_id != user.id or not inc.active:
        raise HTTPException(404, "Income not found")
    return inc


@router.patch("/{income_id}", response_model=IncomeOut)
def update_income(income_id: str, body: IncomeUpdateIn, user: User = Depends(verified_user),
                  db: Session = Depends(get_db)):
    inc = db.get(Income, income_id)
    if not inc or inc.user_id != user.id or not inc.active:
        raise HTTPException(404, "Income not found")
    if body.amount is not None:
        try:
            result = compute_split(body.amount, cycle_service.rule_specs(db, user.id))
            cycle_service.check_limits(result, body.amount)
        except SplitError as e:
            raise HTTPException(422, str(e))
        inc.amount = body.amount
    if body.pay_day is not None:
        inc.pay_day = body.pay_day
        inc.next_run_date = first_pay_date(body.pay_day, date.today())
    audit.log_event(db, user.id, "income.updated", income_id=inc.id)
    db.commit()
    return inc


@router.delete("/{income_id}", status_code=204)
def delete_income(income_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = db.get(Income, income_id)
    if not inc or inc.user_id != user.id or not inc.active:
        raise HTTPException(404, "Income not found")
    inc.active = False
    audit.log_event(db, user.id, "income.deleted", income_id=inc.id)
    db.commit()
