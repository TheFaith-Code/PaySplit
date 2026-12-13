from app.payments.base import TransferResult


class MockProvider:
    """Deterministic provider for tests/demo. Accounts ending in 0000 always fail."""

    def resolve_account(self, account_number: str, bank_code: str) -> str:
        return f"MOCK ACCOUNT {account_number[-4:]}"

    def create_recipient(self, name: str, account_number: str, bank_code: str) -> str:
        return f"RCP_{account_number}"

    def transfer(self, *, reference: str, amount: int, recipient_code: str, reason: str) -> TransferResult:
        if recipient_code.endswith("0000"):
            return TransferResult("failed", reference, "mock: destination rejected")
        return TransferResult("success", reference)

    def verify_transfer(self, reference: str) -> TransferResult:
        return TransferResult("success", reference)
