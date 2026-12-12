import httpx

from app.payments.base import ProviderError, ProviderTimeout, TransferResult


class PaystackProvider:
    """Paystack transfers. Amounts are kobo. Disable transfer OTP in the dashboard for API use."""

    def __init__(self, secret_key: str):
        self.client = httpx.Client(
            base_url="https://api.paystack.co",
            headers={"Authorization": f"Bearer {secret_key}"},
            timeout=15,
        )

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            resp = self.client.request(method, path, **kwargs)
        except httpx.TransportError as e:
            raise ProviderTimeout(str(e)) from e
        try:
            body = resp.json()
        except ValueError:
            raise ProviderError(f"bad response ({resp.status_code})")
        if resp.status_code >= 400 or not body.get("status"):
            raise ProviderError(body.get("message", "provider error"))
        return body["data"]

    def resolve_account(self, account_number: str, bank_code: str) -> str:
        data = self._call("GET", "/bank/resolve", params={"account_number": account_number, "bank_code": bank_code})
        return data["account_name"]

    def create_recipient(self, name: str, account_number: str, bank_code: str) -> str:
        data = self._call("POST", "/transferrecipient", json={
            "type": "nuban", "name": name, "account_number": account_number,
            "bank_code": bank_code, "currency": "NGN"})
        return data["recipient_code"]

    def transfer(self, *, reference: str, amount: int, recipient_code: str, reason: str) -> TransferResult:
        data = self._call("POST", "/transfer", json={
            "source": "balance", "amount": amount, "recipient": recipient_code,
            "reason": reason, "reference": reference})
        status = data.get("status")
        if status == "success":
            return TransferResult("success", reference)
        if status in ("pending", "otp", "received", "processing"):
            return TransferResult("pending", reference)
        return TransferResult("failed", reference, f"provider status: {status}")
