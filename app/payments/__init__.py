from functools import lru_cache

from app.core.config import settings
from app.payments.base import PaymentProvider


@lru_cache
def get_provider() -> PaymentProvider:
    if settings.payment_provider == "paystack":
        from app.payments.paystack import PaystackProvider
        return PaystackProvider(settings.paystack_secret_key)
    from app.payments.mock import MockProvider
    return MockProvider()
