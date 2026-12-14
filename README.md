# PaySplit API

Live API: https://paysplit-8kb4.onrender.com

PaySplit splits a user's salary into wallets and recipients by user-defined rules, every pay cycle.
It is a FastAPI backend (Python 3.12, PostgreSQL via Neon, Dojah for Nigerian KYC, Paystack sandbox for payments, ZeptoMail SMTP for emails).

## Run locally
```bash
pip install -e ".[dev]"
cp .env.example .env          # mock providers work with no keys
uvicorn app.main:app --reload
python -m app.scheduler.worker
pytest -q
```
With Postgres: set `DATABASE_URL`, then `docker compose up --build`.
Swagger UI: http://localhost:8000/docs. Health: http://localhost:8000/health.

## How it works
1. Sign up, sign in, or use sessions (logout revokes a session).
2. Verify identity: BVN + selfie (Dojah; passive liveness, then BVN-to-selfie match). Only the last 4 BVN digits are stored.
3. Create beneficiaries (bank accounts) and wallets (savings pots).
4. Create rules: fixed kobo, percent basis points (1000 = 10%), or one remainder rule.
5. Add an income. A dedicated collection account is created for the user.
6. Salary arrives as a pay-in: the Paystack `charge.success` webhook (production) or the sandbox pay-in endpoint (demo). The pay-in triggers the split.
7. The split moves money from the collection account to the wallet and beneficiaries, and records every movement in a double-entry ledger.

Disbursement is blocked until the user is verified. Verified users have per-transfer and per-cycle caps (`MAX_TRANSFER_KOBO`, `MAX_CYCLE_KOBO`).

## Key endpoints
- Auth: `POST /v1/auth/signup`, `POST /v1/auth/login`, `POST /v1/auth/logout`, `GET /v1/auth/sessions`, `POST /v1/auth/password-reset/request`, `POST /v1/auth/password-reset/confirm`, `POST /v1/auth/change-password`.
- Verification: `POST /v1/verification/kyc`, `GET /v1/verification/account`.
- Recipients, wallets, rules: `POST/GET /v1/recipients`, `POST/GET /v1/wallets`, `POST/GET /v1/rules`; each has a `PATCH /v1/{resource}/{id}` and `DELETE /v1/{resource}/{id}`.
- Income: `POST /v1/income`, `GET /v1/income`, `GET /v1/income/collection-account`, `POST /v1/income/pay-in`, `PATCH/DELETE /v1/income/{id}`.
- Cycles: `POST /v1/cycles/run-now`, `GET /v1/cycles`, `GET /v1/cycles/{id}`, `GET /v1/cycles/{id}/receipt`.
- Ledger: `GET /v1/ledger/balances`, `GET /v1/ledger/entries`, `GET /v1/ledger/summary`, `GET /v1/ledger/statement`.
- Notifications and audit: `GET /v1/notifications`, `GET /v1/audit/events`.

Webhook: `POST /v1/webhooks/paystack` (Paystack signs it with HMAC-SHA512). Set the Paystack dashboard webhook URL to `https://paysplit-8kb4.onrender.com/v1/webhooks/paystack`.

## Money and safety
- Amounts are integer kobo; percents are basis points.
- Percent shares round down; the remainder rule takes the leftover.
- Allocations plus unallocated always equal the income.
- Every movement writes a debit and a credit (double-entry, append-only ledger).
- Transfer references are deterministic per item and attempt; retries and duplicate webhooks cannot pay twice.
- One run per (income, period); unknown provider outcomes are checked before any retry.
- Balances are derived, never stored.

## Deploy
1. Create a free Postgres database (Neon) and copy the connection string.
2. On Render, create a Blueprint from this repo (render.yaml builds the Dockerfile, sets EMBEDDED_WORKER=true).
3. Set `DATABASE_URL` to the Neon string.
4. Set `PAYSTACK_SECRET_KEY` to a test key. Disable transfer OTP in the Paystack dashboard.
5. Set `DOJAH_APP_ID` and `DOJAH_SECRET_KEY`; fund the Dojah wallet.
6. Set `APP_BASE_URL=https://paysplit-8kb4.onrender.com` and the ZeptoMail SMTP values.
7. Redeploy, then open `/docs` and `/health`.

## Deliverables
- OpenAPI: `api/openapi.json`; Swagger UI at `/docs`.
- Postman: `docs/PaySplit.postman_collection.json`.
- Demo script: `python scripts/demo_walkthrough.py https://paysplit-8kb4.onrender.com`.
- Migrations: `migrations/`.
- Tool choices: `docs/TOOL_CHOICES.md`.
