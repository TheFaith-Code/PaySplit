import logging

import httpx

from app.payments.base import ProviderError, ProviderTimeout, TransferResult

log = logging.getLogger(__name__)

# Paystack transfer statuses. Anything else is treated as pending; the webhook decides.
TRANSFER_STATUS = {
    "success": "success",
    "failed": "failed",
    "reversed": "reversed",
    "abandoned": "failed",
    "pending": "pending",
    "otp": "pending",
    "processing": "pending",
    "queued": "pending",
    "received": "pending",
}


class PaystackProvider:
    """Paystack transfers. Amounts are kobo. Disable transfer OTP in the dashboard for API use."""

    def __init__(self, secret_key: str, base_url: str = "https://api.paystack.co",
                 client: httpx.Client | None = None):
        if not secret_key:
            raise RuntimeError("PAYSTACK_SECRET_KEY is required when PAYMENT_PROVIDER=paystack")
        self.client = client or httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {secret_key}"},
            timeout=20,
        )

    def _call(self, method: str, path: str, **kwargs):
        try:
            resp = self.client.request(method, path, **kwargs)
        except httpx.TransportError as e:
            # Outcome unknown. The caller must wait for the webhook, not retry blindly.
            raise ProviderTimeout(f"network error: {e}") from e
        if resp.status_code >= 500:
            raise ProviderTimeout(f"Paystack unavailable ({resp.status_code})")
        try:
            body = resp.json()
        except ValueError:
            raise ProviderError(f"bad response from Paystack ({resp.status_code})")
        if resp.status_code >= 400 or not body.get("status"):
            raise ProviderError(body.get("message") or f"Paystack error ({resp.status_code})")
        return body.get("data")

    @staticmethod
    def _result(data: dict, reference: str) -> TransferResult:
        status = (data or {}).get("status")
        mapped = TRANSFER_STATUS.get(status)
        if mapped == "success":
            return TransferResult("success", reference)
        if mapped == "reversed":
            return TransferResult("reversed", reference)
        if mapped == "failed":
            reason = data.get("gateway_response") or data.get("message") or f"provider status: {status}"
            return TransferResult("failed", reference, str(reason))
        return TransferResult("pending", reference)

    def resolve_account(self, account_number: str, bank_code: str) -> str:
        data = self._call("GET", "/bank/resolve", params={"account_number": account_number, "bank_code": bank_code})
        name = (data or {}).get("account_name")
        if not name:
            raise ProviderError("Paystack returned no account name")
        return name

    def create_recipient(self, name: str, account_number: str, bank_code: str) -> str:
        data = self._call("POST", "/transferrecipient", json={
            "type": "nuban", "name": name, "account_number": account_number,
            "bank_code": bank_code, "currency": "NGN"})
        code = (data or {}).get("recipient_code")
        if not code:
            raise ProviderError("Paystack returned no recipient code")
        return code

    def transfer(self, *, reference: str, amount: int, recipient_code: str, reason: str) -> TransferResult:
        if amount <= 0:
            raise ProviderError("transfer amount must be positive")
        if not reference or len(reference) > 100:
            raise ProviderError("transfer reference must be 1-100 characters")
        try:
            data = self._call("POST", "/transfer", json={
                "source": "balance",
                "amount": amount,
                "recipient": recipient_code,
                "reason": reason[:100],
                "reference": reference,
                "currency": "NGN",
                "metadata": {"provider": "paysplit"},
            })
        except ProviderError as e:
            # A retry can reuse an in-flight reference. Ask for the real status instead of failing.
            if "duplicate" in str(e).lower():
                log.info("duplicate Paystack reference %s, verifying instead", reference)
                return self.verify_transfer(reference)
            raise
        return self._result(data, reference)

    def verify_transfer(self, reference: str) -> TransferResult:
        try:
            data = self._call("GET", f"/transfer/verify/{reference}")
        except ProviderError as e:
            raise ProviderError(f"could not verify transfer {reference}: {e}") from e
        return self._result(data, reference)
