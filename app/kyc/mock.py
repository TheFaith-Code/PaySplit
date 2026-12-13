import base64
import binascii

from app.kyc.base import KycError, LivenessResult, strip_data_uri


class MockKycProvider:
    """Deterministic provider for tests and local demo.

    A Base64 image that decodes to bytes containing b"spoof" fails liveness.
    A BVN ending in 000 fails the face match.
    """

    def check_liveness(self, selfie_image: str) -> LivenessResult:
        raw = strip_data_uri(selfie_image)
        try:
            data = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError) as e:
            raise KycError("selfie_image is not valid Base64") from e
        if len(data) < 32:
            raise KycError("selfie image is too small")
        if b"spoof" in data:
            return LivenessResult(False, 12.0, "mock: liveness failed (spoof image detected)")
        return LivenessResult(True, 99.0)

    def verify_bvn_selfie(self, bvn: str, selfie_image: str) -> tuple[bool, float]:
        if bvn.endswith("000"):
            return False, 20.0
        return True, 99.0
