from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    """The provider definitively rejected the request."""


class ProviderTimeout(ProviderError):
    """Outcome unknown (network). Do NOT retry blindly; wait for the webhook."""


@dataclass
class TransferResult:
    status: str  # success | pending | failed | reversed
    reference: str
    error: str | None = None


@dataclass
class VirtualAccount:
    """A dedicated account that receives the user's salary."""
    account_number: str
    account_name: str
    bank_name: str
    customer_code: str


class PaymentProvider(Protocol):
    def resolve_account(self, account_number: str, bank_code: str) -> str: ...
    def create_recipient(self, name: str, account_number: str, bank_code: str) -> str: ...
    def create_customer(self, email: str, name: str) -> str: ...
    def create_dedicated_account(self, customer_code: str) -> VirtualAccount: ...
    def transfer(self, *, reference: str, amount: int, recipient_code: str, reason: str) -> TransferResult: ...
    def verify_transfer(self, reference: str) -> TransferResult: ...
