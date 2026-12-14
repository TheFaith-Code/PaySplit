"""Run the demo flow against a live API. Usage: python scripts/demo_walkthrough.py [base_url]

Set SELFIE_FILE to a JPEG/PNG path to send a real selfie when KYC_PROVIDER=dojah.
"""

import base64
import json
import os
import sys
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("API_URL", "http://127.0.0.1:8000")).rstrip("/")
V1 = BASE + "/v1"


def call(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(V1 + path, data=data, method=method)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", "Bearer " + token)
    with urllib.request.urlopen(req) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def selfie() -> str:
    path = os.environ.get("SELFIE_FILE")
    if path:
        with open(path, "rb") as f:
            raw = f.read()
    else:
        # Mock KYC only needs a valid Base64 image. Dojah needs a real selfie (set SELFIE_FILE).
        raw = b"demo selfie placeholder for the mock provider"
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode()


def main():
    email = f"demo{os.getpid()}@example.com"
    token = call("POST", "/auth/signup", {"email": email, "password": "password123", "full_name": "Ada"})["access_token"]
    print("1. signed up", email)

    print("2. kyc:", call("POST", "/verification/kyc", {"bvn": "12345678901", "selfie_image": selfie()}, token))

    mom = call("POST", "/recipients", {"label": "Mother", "kind": "external", "bank_code": "058",
                                       "account_number": "0123456789"}, token)["id"]
    sav = call("POST", "/wallets", {"label": "Savings"}, token)["id"]
    print("3. beneficiary + wallet:", mom, sav)

    call("POST", "/rules", {"recipient_id": mom, "kind": "fixed", "value": 10_000_000, "priority": 1}, token)
    call("POST", "/rules", {"recipient_id": sav, "kind": "percent", "value": 1000, "priority": 2}, token)
    print("4. rules created")

    income = call("POST", "/income", {"amount": 60_000_000, "pay_day": 25}, token)["id"]
    print("5. collection account:", call("GET", "/income/collection-account", token=token))
    print("6. preview:", json.dumps(call("POST", "/rules/preview", {"amount": 60_000_000}, token), indent=2))

    result = call("POST", "/income/pay-in", {"amount": 60_000_000}, token)
    print("7. pay-in triggered split:", json.dumps(result, indent=2))
    run_id = result["run"]["id"]

    print("8. receipt:", json.dumps(call("GET", f"/cycles/{run_id}/receipt", token=token), indent=2))
    print("9. balances:", json.dumps(call("GET", "/ledger/balances", token=token), indent=2))
    print("10. reconciliation:", json.dumps(call("GET", "/ledger/summary", token=token), indent=2))
    print("11. notifications:", json.dumps(call("GET", "/notifications", token=token), indent=2))

    again = call("POST", "/cycles/run-now", {"income_id": income}, token)
    print("12. idempotent run-now:", again["id"], again["status"])


if __name__ == "__main__":
    main()
