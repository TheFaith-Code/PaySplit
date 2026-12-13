from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.config import settings
from app.db.session import get_db
from app.kyc import get_kyc_provider
from app.kyc.base import KycError, KycProvider, strip_data_uri
from app.models import User
from app.payments import get_provider
from app.payments.base import PaymentProvider, ProviderError
from app.schemas import KycIn
from app.services import audit

router = APIRouter(prefix="/verification", tags=["verification"])


@router.post("/kyc")
def submit_kyc(body: KycIn, user: User = Depends(current_user), db: Session = Depends(get_db),
               provider: KycProvider = Depends(get_kyc_provider)):
    """Verify a Nigerian BVN against a live selfie.

    Two provider checks must pass: passive liveness on the selfie, then a face match
    between the selfie and the BVN photo on record. The full BVN and the selfie are
    never stored; only the last 4 BVN digits are kept.
    """
    selfie = strip_data_uri(body.selfie_image)
    try:
        liveness = provider.check_liveness(selfie)
    except KycError as e:
        raise HTTPException(502, f"KYC provider error: {e}")

    if not liveness.passed or liveness.score < settings.kyc_liveness_threshold:
        audit.log_event(db, user.id, "kyc.liveness_failed", score=liveness.score)
        db.commit()
        raise HTTPException(422, liveness.detail or "Liveness check failed. Submit a new selfie.")

    try:
        matched, confidence = provider.verify_bvn_selfie(body.bvn, selfie)
    except KycError as e:
        raise HTTPException(502, f"KYC provider error: {e}")

    if not matched or confidence < settings.kyc_face_match_threshold:
        audit.log_event(db, user.id, "kyc.bvn_mismatch", confidence=confidence)
        db.commit()
        raise HTTPException(422, "BVN details do not match the selfie. Check the BVN and try again.")

    user.kyc_status = "verified"
    user.bvn_last4 = body.bvn[-4:]
    audit.log_event(db, user.id, "kyc.verified", liveness_score=liveness.score, face_match=confidence)
    db.commit()
    return {
        "kyc_status": user.kyc_status,
        "liveness": {"passed": True, "score": liveness.score},
        "bvn_match": {"matched": True, "confidence": confidence},
    }


@router.get("/account")
def resolve_account(account_number: str = Query(pattern=r"^\d{10}$"), bank_code: str = Query(pattern=r"^\d{3,6}$"),
                    _: User = Depends(current_user), provider: PaymentProvider = Depends(get_provider)):
    """Bank account name check before adding a recipient."""
    try:
        return {"account_name": provider.resolve_account(account_number, bank_code)}
    except ProviderError as e:
        raise HTTPException(422, str(e))
