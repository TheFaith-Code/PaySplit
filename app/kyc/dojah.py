import logging

import httpx

from app.kyc.base import KycError, LivenessResult, strip_data_uri

log = logging.getLogger(__name__)


class DojahProvider:
    """Dojah (Nigeria) KYC: passive liveness plus BVN-to-selfie match.

    Docs: https://docs.dojah.io/api-reference/biometrics-liveness/liveness-check
          https://docs.dojah.io/api-reference/biometrics-liveness/bvn-nin-selfie
    The secret key is sent as-is, not as a Bearer token. The AppId header is required.
    """

    def __init__(self, app_id: str, secret_key: str, base_url: str = "https://api.dojah.io",
                 client: httpx.Client | None = None):
        if not app_id or not secret_key:
            raise RuntimeError("DOJAH_APP_ID and DOJAH_SECRET_KEY are required when KYC_PROVIDER=dojah")
        self.client = client or httpx.Client(
            base_url=base_url,
            headers={"Authorization": secret_key, "AppId": app_id},
            timeout=30,
        )

    def _post(self, path: str, payload: dict) -> dict:
        try:
            resp = self.client.post(path, json=payload)
        except httpx.TransportError as e:
            raise KycError("identity provider is unreachable, try again") from e
        if resp.status_code >= 500:
            raise KycError("identity provider is unavailable, try again")
        try:
            body = resp.json()
        except ValueError:
            raise KycError(f"bad response from identity provider ({resp.status_code})")
        if resp.status_code >= 400:
            message = body.get("error") or body.get("message") or "identity check failed"
            raise KycError(str(message))
        entity = body.get("entity")
        if entity is None:
            raise KycError("identity provider returned no result")
        return entity

    def check_liveness(self, selfie_image: str) -> LivenessResult:
        entity = self._post("/api/v1/ml/liveness", {"image": strip_data_uri(selfie_image)})
        liveness = entity.get("liveness") or {}
        score = float(liveness.get("liveness_probability") or 0)
        passed = bool(liveness.get("liveness_check")) and score >= 50
        detail = None
        if not passed:
            face = entity.get("face") or {}
            detail = face.get("message") or "selfie did not pass the liveness check"
        return LivenessResult(passed=passed, score=score, detail=detail)

    def verify_bvn_selfie(self, bvn: str, selfie_image: str) -> tuple[bool, float]:
        entity = self._post("/api/v1/kyc/bvn/verify", {
            "bvn": bvn,
            "selfie_image": strip_data_uri(selfie_image),
        })
        match = entity.get("selfie_verification") or {}
        confidence = float(match.get("confidence_value") or 0)
        return bool(match.get("match")), confidence
