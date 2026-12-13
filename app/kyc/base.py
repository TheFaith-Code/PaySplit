from dataclasses import dataclass
from typing import Protocol


class KycError(Exception):
    """The KYC provider rejected the request or is unavailable."""


@dataclass
class LivenessResult:
    passed: bool
    score: float  # 0-100
    detail: str | None = None


class KycProvider(Protocol):
    """Nigerian identity check: passive selfie liveness plus BVN face match."""

    def check_liveness(self, selfie_image: str) -> LivenessResult: ...

    def verify_bvn_selfie(self, bvn: str, selfie_image: str) -> tuple[bool, float]: ...


def strip_data_uri(image: str) -> str:
    """Providers want raw Base64, not a data: URI."""
    value = image.strip()
    if value.startswith("data:") and "," in value:
        return value.split(",", 1)[1]
    return value
