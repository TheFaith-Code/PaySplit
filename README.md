# PaySplit API(https://paysplit-8kb4.onrender.com/docs)

Backend that splits a user's salary across savings and people on every pay cycle, per user-defined rules.

A salary pay-in lands in a **dedicated collection account**. A verified Paystack pay-in (or a sandbox
pay-in during the demo) triggers the split engine: money moves from the collection account to the user
wallet, then to beneficiaries and savings wallets. Every movement is a double-entry ledger row.

## Quick start
```bash
pip install -e ".[dev]"
cp .env.example .env                   # mock providers work with no keys
uvicorn app.main:app --reload           # SQLite by default, mock KYC/payments
python -m app.scheduler.worker          # scheduler (or set EMBEDDED_WORKER=true)
pytest -q
```
Docs UI: http://localhost:8000/docs. Health: http://localhost:8000/health.

With Postgres: set `DATABASE_URL`, then `docker compose up --build`.

The API runs `alembic upgrade head` on startup (`AUTO_MIGRATE=true`). A database created before
Alembic existed is stamped automatically on startup. To run migrations yourself:
`python -m alembic upgrade head`.

## Core flow
1. `POST /v1/auth/signup` -> JWT session.
2. `POST /v1/verification/kyc` with an 11-digit BVN and a Base64 selfie. Dojah checks passive
   liveness, then matches the selfie to the BVN photo. Only the last 4 BVN digits are stored.
3. `POST /v1/recipients` (bank beneficiary) and `POST /v1/wallets` (savings pot).
4. `POST /v1/rules` with `fixed` kobo, `percent` basis points (1000 = 10%), or `remainder`.
5. `POST /v1/income` creates the income source and assigns a dedicated collection account.
6. Salary pay-in:
   - real sandbox: Paystack `charge.success` webhook to `POST /v1/webhooks/paystack`, or
   - demo: `POST /v1/income/pay-in` (`ALLOW_SIMULATED_PAYIN=true`).
   The pay-in triggers the split immediately.
7. Manual trigger: `POST /v1/cycles/run-now`. If no funds arrived, the sandbox creates the pay-in first.
8. Read `GET /v1/cycles`, `GET /v1/cycles/{id}/receipt`, `GET /v1/ledger/balances`,
   `GET /v1/ledger/entries`, `GET /v1/ledger/statement` and `GET /v1/ledger/summary`.

## Requirements and where they live
| Requirement | Implementation |
|---|---|
| Auth: signup, login, sessions, password reset | `app/api/v1/auth.py`, `app/services/auth_service.py`. JWT carries a session id; logout revokes it. Reset uses a single-use hashed token and revokes all sessions. |
| KYC + liveness | `app/api/v1/verification.py`, `app/kyc/dojah.py`. |
| Disbursement blocked until verified; tiered limits | `verified_user` dependency, `kyc_tier`, `app/services/cycle_service.py:check_limits`. Tier 0 = blocked; tier 1 = capped per transfer and per cycle. |
| Dedicated collection account and pay-in trigger | `app/services/payin_service.py`, `app/payments/paystack.py`, `app/api/v1/webhooks.py`. Funds never debit a user's external bank account. |
| Wallets, beneficiaries, rules CRUD | `app/api/v1/wallets.py`, `recipients.py`, `rules.py` (`POST`, `GET`, `GET one`, `PATCH`, `DELETE`). |
| Execute splits automatically and manually | Scheduler `app/scheduler/worker.py` (only runs when the collection account holds the salary) and `POST /v1/cycles/run-now`. One run per `(income, period)`. |
| History, balances, receipts, statements | `app/api/v1/ledger.py`, `cycles.py` (`/receipt`). |
| Accurate money and audit trail | Integer kobo, floor for percents plus optional remainder, double-entry append-only ledger, derived balances, `/ledger/summary` reconciliation. |
| Safe retries, no double payment | Deterministic reference per item attempt; unknown outcomes are verified with the provider before any retry; duplicate webhooks are idempotent; failed items stop after `MAX_TRANSFER_ATTEMPTS`. |
| No double-run per pay cycle | Unique `(income_id, period)`, unique pay-in reference, savepoint insert, `SKIP LOCKED` claims. |
| Secure API | bcrypt, short-lived JWT sessions, per-IP auth rate limit, input validation, webhook HMAC-SHA512, secrets in env, CORS allowlist, audit events, no full BVN/selfie storage. |
| Notifications and transactional emails | `app/services/notifications.py`, `app/services/email.py` (ZeptoMail SMTP). Events: KYC result, pay-in held, completed/partial/failed run, failed transfer, password change. |
| Documented API | Swagger at `/docs`, `api/openapi.json`, `docs/PaySplit.postman_collection.json`, `docs/curl_examples.md`. |

## Approach
- `app/engine/split.py`: pure split logic. Rule kinds: `percent` (basis points), `fixed` (kobo),
  `remainder`. Over-allocation is rejected when rules are created and again at run time. Percent
  rounding floors, so allocations can never exceed the income; the leftover stays unallocated or
  goes to the single remainder rule.
- `app/services/ledger_service.py`: double-entry, append-only. Balances are derived, never stored.
  Accounts: `external:payin`, `user:<id>:collection`, `user:<id>:wallet`, `recipient:<id>`.
- `app/services/payin_service.py`: records the pay-in once per provider reference, credits the
  collection account, then starts and executes the run. A second pay-in in the same period is held,
  not split, so no cycle ever runs twice.
- `app/services/cycle_service.py`: one `CycleRun` per (income, period), one `RunItem` per rule.
  Transfer references are deterministic per item and attempt. Failed items retry up to
  `MAX_TRANSFER_ATTEMPTS`; an unknown outcome (timeout/pending) is verified with the provider before
  a new reference is used. Runs end `completed`, `partial` or `failed`.
- `app/scheduler/worker.py`: claims due incomes with `SKIP LOCKED`, runs only when funds arrived,
  and retries pending items.
- `app/payments/`: `PaymentProvider` protocol with Paystack and mock adapters. Paystack handles
  account resolve, transfer recipient, customer, dedicated account and transfers.
- KYC: `app/kyc/` has a `KycProvider` protocol and a Dojah adapter. `KYC_PROVIDER=mock` gives a
  deterministic provider for tests.

### Verification tiers
- Tier 0 (unverified): sign up, sign in, read own data and KYC only. No recipients, income, rules or disbursement.
- Tier 1 (BVN + liveness passed): full access, capped by `MAX_TRANSFER_KOBO` and `MAX_CYCLE_KOBO`.

### Money safety details
- Reference: `sha256("{run_id}:{rule_id}:{attempt}")[:40]`; a repeat call cannot pay twice.
- Provider "duplicate reference" responses are resolved with `verify_transfer`, not treated as failures.
- Webhook amounts must match the item amount; duplicate events apply once.
- Late success after a failed item books one ledger entry only.
- Reversals post the opposite ledger pair and restore the wallet balance.

## Deploy on Render + Neon + Paystack + Dojah
1. Create a free Neon Postgres database and copy the connection string.
2. On Render, create a **Blueprint** from this repo. `render.yaml` builds the `Dockerfile` and sets
   `EMBEDDED_WORKER=true`, `ENVIRONMENT=production`.
3. Set `DATABASE_URL` to the Neon string.
4. Set `PAYSTACK_SECRET_KEY` to a **test (sandbox)** key. Webhook URL:
   `https://<service>.onrender.com/v1/webhooks/paystack`. Subscribe to `transfer.*` and `charge.success`.
5. Set `DOJAH_APP_ID` and `DOJAH_SECRET_KEY`. Fund the Dojah wallet; each BVN check costs credits.
6. Set `APP_BASE_URL` to the live URL and fill the SMTP values (`SMTP_PASSWORD` etc.).
7. In the Paystack dashboard, disable transfer OTP for the sandbox account. Enable dedicated
   accounts/virtual accounts for the test business if Paystack asks for it.
8. Deploy, then open `/docs` and `/health`. Run
   `python scripts/demo_walkthrough.py https://<service>.onrender.com`.

If a dedicated account cannot be assigned, `POST /v1/income/collection-account` retries it and
the sandbox pay-in endpoint still demonstrates the split.

**Upgrade note:** this version adds sessions. Tokens issued by an older build stop working after
the deploy; sign in again.

## Demo (3–5 min)(https://www.loom.com/share/69ec29bd837a49908fb67f2dcfa101f3)
Run `python scripts/demo_walkthrough.py https://<service>.onrender.com` (no extra packages). It shows:
1. Sign up and JWT.
2. KYC (BVN + selfie).
3. Create a beneficiary and a savings wallet, then fixed + percent rules.
4. Create income and show the dedicated collection account.
5. Preview the split.
6. Send a sandbox pay-in; the split runs automatically.
7. Show cycles, receipt, balances, statement and notifications.

A failed transfer can be shown with a mock recipient whose account ends in `0000`; set
`MAX_TRANSFER_ATTEMPTS` and watch retries stop at `partial`.

## Deliverables
- OpenAPI: `api/openapi.json` (regenerate with `python scripts/export_openapi.py`) and Swagger UI at `/docs`.
- Postman: `docs/PaySplit.postman_collection.json` (regenerate with `python scripts/make_postman.py`).
  Set `base_url`, run **Signup** once; the token is saved to `token` for the other requests.
- Demo script: `scripts/demo_walkthrough.py`, plus the curl walkthrough in `docs/curl_examples.md`.
- Migrations: `migrations/`, including the initial schema and the sessions/pay-in migration.
- Tool choices: `docs/TOOL_CHOICES.md`.
- CI: `.github/workflows/ci.yml` runs ruff and pytest on every push.
