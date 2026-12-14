import base64
import hashlib
import hmac
import json
from datetime import date

from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import SessionLocal
from app.models import LedgerEntry
from app.payments import get_provider
from app.scheduler.worker import run_once

NGN = 100
SELFIE = base64.b64encode(b"live selfie image bytes in front of a camera" * 2).decode()


def setup_user(client):
    r = client.post("/v1/auth/signup", json={"email": "ada@example.com", "password": "password123", "full_name": "Ada"})
    assert r.status_code == 201
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = client.post("/v1/verification/kyc", json={"bvn": "12345678901", "selfie_image": SELFIE}, headers=h)
    assert r.status_code == 200, r.text
    return h


def add_recipient(client, h, label, kind="external", acct="0123456789"):
    body = {"label": label, "kind": kind}
    if kind == "external":
        body |= {"bank_code": "058", "account_number": acct}
    r = client.post("/v1/recipients", json=body, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_rule(client, h, rid, kind, value=0, priority=0):
    r = client.post("/v1/rules", json={"recipient_id": rid, "kind": kind, "value": value, "priority": priority}, headers=h)
    assert r.status_code == 201, r.text


def other_day() -> int:
    return date.today().day % 28 + 1  # never "due today", so only run-now/worker retries act


def ledger_is_balanced() -> bool:
    with SessionLocal() as db:
        def total(direction: str) -> int:
            return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(LedgerEntry.direction == direction))

        return total("debit") == total("credit")


def test_brief_example_end_to_end(client):
    h = setup_user(client)
    emergency = add_recipient(client, h, "Emergency", "savings")
    mom, bro = add_recipient(client, h, "Mother", acct="1111111111"), add_recipient(client, h, "Brother", acct="2222222222")
    savings = add_recipient(client, h, "Savings", "savings")
    add_rule(client, h, emergency, "percent", 1000, 1)
    add_rule(client, h, mom, "fixed", 100_000 * NGN, 2)
    add_rule(client, h, bro, "fixed", 50_000 * NGN, 3)
    add_rule(client, h, savings, "fixed", 200_000 * NGN, 4)

    inc = client.post("/v1/income", json={"amount": 600_000 * NGN, "pay_day": other_day()}, headers=h).json()
    run = client.post("/v1/cycles/run-now", json={"income_id": inc["id"]}, headers=h).json()
    assert run["status"] == "completed"
    assert run["unallocated"] == 190_000 * NGN
    assert sorted(i["amount"] for i in run["items"]) == [50_000 * NGN, 60_000 * NGN, 100_000 * NGN, 200_000 * NGN]

    bal = client.get("/v1/ledger/balances", headers=h).json()
    assert bal["wallet"] == 190_000 * NGN
    assert {r["label"]: r["total_sent"] for r in bal["recipients"]}["Mother"] == 100_000 * NGN
    assert ledger_is_balanced()

    # Idempotent: same period again changes nothing.
    again = client.post("/v1/cycles/run-now", json={"income_id": inc["id"]}, headers=h).json()
    assert again["id"] == run["id"]
    assert client.get("/v1/ledger/balances", headers=h).json()["wallet"] == 190_000 * NGN


def test_failed_transfer_retries_then_partial(client):
    h = setup_user(client)
    good, bad = add_recipient(client, h, "Good", acct="1111111111"), add_recipient(client, h, "Bad", acct="2222220000")
    add_rule(client, h, good, "fixed", 1000 * NGN, 1)
    add_rule(client, h, bad, "fixed", 500 * NGN, 2)
    inc = client.post("/v1/income", json={"amount": 5000 * NGN, "pay_day": other_day()}, headers=h).json()

    run = client.post("/v1/cycles/run-now", json={"income_id": inc["id"]}, headers=h).json()
    assert run["status"] == "processing"  # one item failed, attempts left
    with SessionLocal() as db:
        for _ in range(settings.max_transfer_attempts - 1):
            run_once(db, get_provider())
    run = client.get(f"/v1/cycles/{run['id']}", headers=h).json()
    assert run["status"] == "partial"
    assert sorted(i["status"] for i in run["items"]) == ["failed", "succeeded"]
    assert client.get("/v1/ledger/balances", headers=h).json()["wallet"] == 4000 * NGN
    assert ledger_is_balanced()


def test_over_allocation_rejected_at_rule_creation(client):
    h = setup_user(client)
    a, b = add_recipient(client, h, "A", acct="1111111111"), add_recipient(client, h, "B", acct="2222222222")
    client.post("/v1/income", json={"amount": 1000 * NGN, "pay_day": other_day()}, headers=h)
    add_rule(client, h, a, "fixed", 800 * NGN)
    r = client.post("/v1/rules", json={"recipient_id": b, "kind": "fixed", "value": 300 * NGN}, headers=h)
    assert r.status_code == 422


def test_kyc_required_and_auth_required(client):
    assert client.get("/v1/rules").status_code in (401, 403)
    r = client.post("/v1/auth/signup", json={"email": "x@example.com", "password": "password123", "full_name": "X"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.post("/v1/income", json={"amount": 100, "pay_day": 1}, headers=h).status_code == 403


def test_kyc_rejects_spoof_and_bvn_mismatch(client):
    r = client.post("/v1/auth/signup", json={"email": "k@example.com", "password": "password123", "full_name": "K"})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    spoof = base64.b64encode(b"spoof: a printed photo of a face held up to the camera" * 2).decode()
    r = client.post("/v1/verification/kyc", json={"bvn": "12345678901", "selfie_image": spoof}, headers=h)
    assert r.status_code == 422
    assert "liveness" in r.json()["detail"].lower()

    r = client.post("/v1/verification/kyc", json={"bvn": "12345678000", "selfie_image": SELFIE}, headers=h)
    assert r.status_code == 422
    assert "bvn" in r.json()["detail"].lower()

    r = client.get("/v1/rules", headers=h)
    assert r.status_code == 200  # GET rules only needs a login
    r = client.post("/v1/income", json={"amount": 100, "pay_day": 1}, headers=h)
    assert r.status_code == 403  # still unverified

    data_uri = "data:image/jpeg;base64," + SELFIE
    r = client.post("/v1/verification/kyc", json={"bvn": "12345678901", "selfie_image": data_uri}, headers=h)
    assert r.status_code == 200
    assert r.json()["kyc_status"] == "verified"


def test_webhook_reversal_restores_wallet(client, monkeypatch):
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_x")
    h = setup_user(client)
    mom = add_recipient(client, h, "Mother", acct="1111111111")
    add_rule(client, h, mom, "fixed", 1000 * NGN)
    inc = client.post("/v1/income", json={"amount": 5000 * NGN, "pay_day": other_day()}, headers=h).json()
    run = client.post("/v1/cycles/run-now", json={"income_id": inc["id"]}, headers=h).json()
    ref = run["items"][0]["provider_reference"]

    body = json.dumps({"event": "transfer.reversed", "data": {"reference": ref, "amount": 1000 * NGN}}).encode()
    sig = hmac.new(b"sk_test_x", body, hashlib.sha512).hexdigest()
    assert client.post("/v1/webhooks/paystack", content=body, headers={"x-paystack-signature": "bad"}).status_code == 401
    assert client.post("/v1/webhooks/paystack", content=body, headers={"x-paystack-signature": sig}).status_code == 200
    assert client.post("/v1/webhooks/paystack", content=body, headers={"x-paystack-signature": sig}).status_code == 200  # duplicate

    assert client.get("/v1/ledger/balances", headers=h).json()["wallet"] == 5000 * NGN
    assert client.get(f"/v1/cycles/{run['id']}", headers=h).json()["items"][0]["status"] == "reversed"
    assert ledger_is_balanced()


def test_auth_rate_limit_blocks_many_attempts(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_per_minute", 2)
    body = {"email": "nobody@example.com", "password": "password123"}
    assert client.post("/v1/auth/login", json=body).status_code == 401
    assert client.post("/v1/auth/login", json=body).status_code == 401
    r = client.post("/v1/auth/login", json=body)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1


def test_cors_preflight_allows_browser_client(client):
    r = client.options("/v1/rules", headers={
        "Origin": "https://app.example.com",
        "Access-Control-Request-Method": "GET",
    })
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"
