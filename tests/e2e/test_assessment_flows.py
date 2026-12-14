import base64
import hashlib
import hmac
import json
from datetime import date

from app.core.config import settings
from app.payments.base import TransferResult
from app.payments.mock import MockProvider

NGN = 100
SELFIE = base64.b64encode(b"live selfie image bytes in front of a camera" * 2).decode()


def signup(client, email="ada@example.com", password="password123"):
    r = client.post("/v1/auth/signup", json={"email": email, "password": password, "full_name": "Ada"})
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def verify(client, token):
    r = client.post("/v1/verification/kyc", json={"bvn": "12345678901", "selfie_image": SELFIE},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text


def setup(client, email="ada@example.com"):
    token = signup(client, email)
    verify(client, token)
    h = {"Authorization": f"Bearer {token}"}
    mom = client.post("/v1/recipients", json={"label": "Mother", "kind": "external", "bank_code": "058",
                                              "account_number": "1111111111"}, headers=h).json()["id"]
    sav = client.post("/v1/wallets", json={"label": "Savings"}, headers=h).json()["id"]
    assert client.post("/v1/rules", json={"recipient_id": mom, "kind": "fixed", "value": 10_000_000,
                                          "priority": 1}, headers=h).status_code == 201
    assert client.post("/v1/rules", json={"recipient_id": sav, "kind": "percent", "value": 1000,
                                          "priority": 2}, headers=h).status_code == 201
    inc = client.post("/v1/income", json={"amount": 60_000_000, "pay_day": date.today().day % 28 + 1},
                      headers=h).json()["id"]
    return h, mom, sav, inc


def webhook(client, body: dict, key="sk_test_x"):
    raw = json.dumps(body).encode()
    sig = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
    return client.post("/v1/webhooks/paystack", content=raw, headers={"x-paystack-signature": sig})


def test_sessions_logout_and_login(client):
    token = signup(client)
    h = {"Authorization": f"Bearer {token}"}
    assert client.get("/v1/recipients", headers=h).status_code == 200

    assert client.post("/v1/auth/logout", headers=h).status_code == 204
    assert client.get("/v1/recipients", headers=h).status_code == 401

    r = client.post("/v1/auth/login", json={"email": "ada@example.com", "password": "password123"})
    assert r.status_code == 200, r.text
    token2 = r.json()["access_token"]
    h2 = {"Authorization": f"Bearer {token2}"}
    assert client.get("/v1/recipients", headers=h2).status_code == 200

    sessions = client.get("/v1/auth/sessions", headers=h2).json()
    assert len(sessions) == 2
    active = [s for s in sessions if s["revoked_at"] is None]
    assert len(active) == 1
    assert client.delete(f"/v1/auth/sessions/{active[0]['id']}", headers=h2).status_code == 204
    assert client.get("/v1/recipients", headers=h2).status_code == 401


def test_password_reset_is_single_use_and_revokes_sessions(client):
    token = signup(client)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/v1/auth/password-reset/request", json={"email": "ada@example.com"})
    assert r.status_code == 200
    reset = r.json()["dev_token"]
    assert reset

    r = client.post("/v1/auth/password-reset/confirm", json={"token": reset, "new_password": "newpassword123"})
    assert r.status_code == 200, r.text
    new_token = r.json()["access_token"]
    assert client.get("/v1/recipients", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200
    assert client.get("/v1/recipients", headers=h).status_code == 401  # old session revoked

    assert client.post("/v1/auth/login", json={"email": "ada@example.com",
                                               "password": "password123"}).status_code == 401
    assert client.post("/v1/auth/login", json={"email": "ada@example.com",
                                               "password": "newpassword123"}).status_code == 200
    again = client.post("/v1/auth/password-reset/confirm", json={"token": reset, "new_password": "anotherpass123"})
    assert again.status_code == 400


def test_dedicated_account_and_payin_drives_the_split(client, monkeypatch):
    monkeypatch.setattr(settings, "paystack_secret_key", "sk_test_x")
    h, _mom, _sav, _inc = setup(client)

    account = client.get("/v1/income/collection-account", headers=h)
    assert account.status_code == 200, account.text
    account = account.json()
    assert account["account_number"]
    assert client.get("/v1/ledger/balances", headers=h).json()["collection"] == 0

    r = client.post("/v1/income/pay-in", json={"amount": 60_000_000}, headers=h)
    assert r.status_code == 201, r.text
    result = r.json()
    assert result["payin"]["status"] == "processed"
    assert result["run"]["status"] == "completed"
    assert result["run"]["trigger"] == "payin"
    assert client.get("/v1/ledger/balances", headers=h).json()["collection"] == 0
    assert client.get("/v1/ledger/summary", headers=h).json()["reconciled"] is True
    runs_before = len(client.get("/v1/cycles", headers=h).json())

    # Duplicate provider callback: same reference, no second credit and no second run.
    body = {"event": "charge.success", "data": {
        "reference": result["payin"]["provider_reference"], "amount": 60_000_000,
        "metadata": {"collection_account_number": account["account_number"]}}}
    assert webhook(client, body).status_code == 200
    assert len(client.get("/v1/cycles", headers=h).json()) == runs_before
    assert client.get("/v1/ledger/summary", headers=h).json()["reconciled"] is True

    # A real new pay-in in the same period is recorded but held, never split twice.
    body["data"]["reference"] = "paystack-ref-extra"
    assert webhook(client, body).status_code == 200
    assert len(client.get("/v1/cycles", headers=h).json()) == runs_before
    assert client.get("/v1/ledger/balances", headers=h).json()["collection"] == 60_000_000
    assert client.get("/v1/ledger/summary", headers=h).json()["reconciled"] is True


def test_wallet_recipient_rule_crud_and_receipt(client):
    h, mom, sav, inc = setup(client)
    wallets = client.get("/v1/wallets", headers=h).json()
    assert [w["label"] for w in wallets] == ["Savings"]
    assert client.patch(f"/v1/wallets/{sav}", json={"label": "Rainy day"}, headers=h).json()["label"] == "Rainy day"

    updated = client.patch(f"/v1/recipients/{mom}", json={"label": "Mum"}, headers=h)
    assert updated.status_code == 200 and updated.json()["label"] == "Mum"
    bank = client.patch(f"/v1/recipients/{mom}", json={"bank_code": "058", "account_number": "2222222222"},
                        headers=h)
    assert bank.status_code == 200 and bank.json()["account_number"] == "2222222222"

    rules = client.get("/v1/rules", headers=h).json()
    percent_rule = next(r for r in rules if r["kind"] == "percent")
    r = client.patch(f"/v1/rules/{percent_rule['id']}", json={"value": 2000}, headers=h)
    assert r.status_code == 200 and r.json()["value"] == 2000
    assert client.patch(f"/v1/rules/{percent_rule['id']}", json={"kind": "fixed", "value": 0},
                        headers=h).status_code == 422

    # An active rule blocks deletion of its wallet.
    assert client.delete(f"/v1/wallets/{sav}", headers=h).status_code == 409
    for rule in client.get("/v1/rules", headers=h).json():
        assert client.delete(f"/v1/rules/{rule['id']}", headers=h).status_code == 204
    assert client.delete(f"/v1/wallets/{sav}", headers=h).status_code == 204

    run = client.post("/v1/cycles/run-now", json={"income_id": inc}, headers=h)
    assert run.status_code == 200, run.text
    receipt = client.get(f"/v1/cycles/{run.json()['id']}/receipt", headers=h)
    assert receipt.status_code == 200
    body = receipt.json()
    assert body["receipt_number"] and body["amount_received"] == 60_000_000
    assert body["total_sent"] + body["unallocated"] == body["amount_received"]


def test_statement_csv_and_notifications(client):
    h, _mom, _sav, inc = setup(client)
    assert client.post("/v1/cycles/run-now", json={"income_id": inc}, headers=h).status_code == 200

    statement = client.get("/v1/ledger/statement", headers=h)
    assert statement.status_code == 200
    body = statement.json()
    assert body["total_in"] == body["total_out"] + body["closing_balance"]
    today = date.today()
    dated = client.get(f"/v1/ledger/statement?start_date={today.isoformat()}&end_date={today.isoformat()}", headers=h)
    assert dated.status_code == 200, dated.text
    assert dated.json()["total_in"] > 0
    csv = client.get("/v1/ledger/statement?format=csv", headers=h)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "txn_id" in csv.text

    notes = client.get("/v1/notifications", headers=h).json()
    assert any(n["type"] == "kyc.verified" for n in notes)
    assert any(n["type"] == "run.completed" for n in notes)
    assert client.post(f"/v1/notifications/{notes[0]['id']}/read", headers=h).json()["read"] is True
    assert client.post("/v1/notifications/read-all", headers=h).status_code == 204

    events = client.get("/v1/audit/events", headers=h).json()
    assert any(e["event"] == "kyc.verified" for e in events)


def test_verified_tier_limits_are_enforced(client, monkeypatch):
    h, _mom, _sav, inc = setup(client)
    monkeypatch.setattr(settings, "max_transfer_kobo", 1_000_000)
    r = client.post("/v1/rules", json={"recipient_id": _mom, "kind": "fixed", "value": 2_000_000}, headers=h)
    assert r.status_code == 422
    assert "limit" in r.json()["detail"]

    monkeypatch.setattr(settings, "max_cycle_kobo", 1_000_000)
    assert client.post("/v1/cycles/run-now", json={"income_id": inc}, headers=h).status_code == 422


def test_pending_transfer_is_reconciled_before_retry(client, monkeypatch):
    h, mom, _sav, inc = setup(client)

    def pending(self, *, reference, amount, recipient_code, reason):
        return TransferResult("pending", reference)

    def success(self, reference):
        return TransferResult("success", reference)

    monkeypatch.setattr(MockProvider, "transfer", pending)
    monkeypatch.setattr(MockProvider, "verify_transfer", success)

    run = client.post("/v1/cycles/run-now", json={"income_id": inc}, headers=h).json()
    assert run["status"] == "processing"
    item = next(i for i in run["items"] if i["recipient_id"] == mom)
    assert item["status"] == "processing" and item["attempts"] == 1

    # The next pass asks the provider about the same reference instead of paying again.
    again = client.post("/v1/cycles/run-now", json={"income_id": inc}, headers=h).json()
    assert again["id"] == run["id"]
    done = next(i for i in again["items"] if i["recipient_id"] == mom)
    assert done["status"] == "succeeded" and done["attempts"] == 1
    assert again["status"] == "completed"
    assert client.get("/v1/ledger/balances", headers=h).json()["wallet"] == 60_000_000 - 10_000_000 - 6_000_000
