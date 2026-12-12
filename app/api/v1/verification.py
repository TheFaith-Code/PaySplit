from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db.session import get_db
from app.models import User
from app.payments import get_provider
from app.payments.base import PaymentProvider, ProviderError
from app.schemas import KycIn
from app.services import audit

router = APIRouter(prefix="/verification", tags=["verification"])


@router.post("/kyc")
def submit_kyc(body: KycIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    # DEMO: format check only. Swap in a real BVN/NIN provider (Dojah, Smile ID, Paystack identity)
    # here. Only the last 4 digits are kept.
    user.kyc_status = "verified"
    user.bvn_last4 = body.bvn[-4:]
    audit.log_event(db, user.id, "kyc.verified")
    db.commit()
    return {"kyc_status": user.kyc_status}


@router.get("/account")
def resolve_account(account_number: str = Query(pattern=r"^\d{10}$"), bank_code: str = Query(pattern=r"^\d{3,6}$"),
                    _: User = Depends(current_user), provider: PaymentProvider = Depends(get_provider)):
    """Bank account name check before adding a recipient."""
    try:
        return {"account_name": provider.resolve_account(account_number, bank_code)}
    except ProviderError as e:
        raise HTTPException(422, str(e))
