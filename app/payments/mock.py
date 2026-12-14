import hashlib

from app.payments.base import TransferResult, VirtualAccount


class MockProvider:
    """Deterministic provider for tests/demo. Accounts ending in 0000 always fail."""

    def resolve_account(self, account_number: str, bank_code: str) -> str:
        return f"MOCK ACCOUNT {account_number[-4:]}"

    def create_recipient(self, name: str, account_number: str, bank_code: str) -> str:
        return f"RCP_{account_number}"

    def create_customer(self, email: str, name: str) -> str:
        return "CUS_" + hashlib.sha256(email.encode()).hexdigest()[:16]

    def create_dedicated_account(self, customer_code: str) -> VirtualAccount:
        digits = str(int(hashlib.sha256(customer_code.encode()).hexdigest(), 16))[:9].rjust(9, "0")
        return VirtualAccount(account_number="9" + digits, account_name="PAYSPLIT SANDBOX / TEST",
                              bank_name="PaySplit Sandbox Bank", customer_code=customer_code)

    def transfer(self, *, reference: str, amount: int, recipient_code: str, reason: str) -> TransferResult:
        if recipient_code.endswith("0000"):
            return TransferResult("failed", reference, "mock: destination rejected")
        return TransferResult("success", reference)

    def verify_transfer(self, reference: str) -> TransferResult:
        # A reference only reaches verify when its earlier call had an unknown outcome.
        return TransferResult("success", reference)
