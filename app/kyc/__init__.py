from functools import lru_cache

from app.core.config import settings
from app.kyc.base import KycProvider


@lru_cache
def get_kyc_provider() -> KycProvider:
    if settings.kyc_provider == "dojah":
        from app.kyc.dojah import DojahProvider
        return DojahProvider(settings.dojah_app_id, settings.dojah_secret_key, settings.dojah_base_url)
    from app.kyc.mock import MockKycProvider
    return MockKycProvider()
