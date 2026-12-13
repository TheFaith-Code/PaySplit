# PaySplit API

Backend that splits a user's salary across savings and people on every pay cycle, per user-defined rules.

## Run locally
```bash
pip install -e ".[dev]"
uvicorn app.main:app --reload          # SQLite by default, mock payments
python -m app.scheduler.worker          # scheduler (or set EMBEDDED_WORKER=true)
pytest -q
```
Docs UI: http://localhost:8000/docs. With Postgres: `cp .env.example .env && docker compose up --build`.

The API runs `alembic upgrade head` on startup (`AUTO_MIGRATE=true`). To run it yourself: `python -m alembic upgrade head`. A database created before Alembic existed needs `python -m alembic stamp head` once.

## Deploy (free tier)
1. Create a free Postgres database (Neon or Render Postgres) and copy its connection string.
2. On Render, create a **Blueprint** from this repo. `render.yaml` builds the `Dockerfile` and sets `EMBEDDED_WORKER=true`.
3. Use Neon for the database: copy the hosted connection string into `DATABASE_URL`. It works on the free plan and does not sleep with the web service.
4. Set `PAYSTACK_SECRET_KEY` to a **test (sandbox)** key. `render.yaml` sets `PAYMENT_PROVIDER=paystack`.
5. Set `DOJAH_APP_ID` and `DOJAH_SECRET_KEY` from the Dojah dashboard. `render.yaml` sets `KYC_PROVIDER=dojah`. Fund the Dojah wallet; each BVN check costs credits.
6. In the Paystack dashboard, turn **off transfer OTP** for the sandbox account. Otherwise transfers wait for a code.
7. After the deploy, open `https://<service>.onrender.com/docs` and `https://<service>.onrender.com/health`. Run `python scripts/demo_walkthrough.py https://<service>.onrender.com` to test the whole flow, including the live Paystack sandbox adapter.

Another Docker host works too: build `Dockerfile`, set the same env vars, and expose `$PORT`.

## Demo flow (3–5 min)
Run `docs/curl_examples.md` top to bottom against the live URL. If `jq` is not installed, run `python scripts/demo_walkthrough.py https://<service>.onrender.com` instead; it needs no extra packages and prints every step. It shows:
1. Sign up and get a JWT.
2. Complete KYC: BVN plus a live selfie. Dojah checks liveness, then matches the selfie to the BVN photo.
3. Create recipients: savings and Mother.
4. Create rules: 100,000 fixed to Mother and 10% to savings.
5. Add income of 600,000 and preview the split.
6. Run the cycle and show each transfer in `GET /v1/cycles`, `GET /v1/ledger/entries` and `GET /v1/ledger/balances`.

A failed transfer can be shown by setting a mock failure, then calling `POST /v1/payments/webhook/paystack` with `transfer.failed`; the item reverses and the wallet balance returns.

## Approach
- `app/engine/split.py`: pure split logic. Rule kinds: `percent` (basis points), `fixed` (kobo), `remainder`. Over-allocation is rejected when rules are created and again at run time.
- `app/services/ledger_service.py`: double-entry, append-only; balances derived.
- `app/services/cycle_service.py`: one `CycleRun` per (income, period), one `RunItem` per rule. Transfer references are deterministic per item and attempt, so retries and duplicate webhooks cannot pay twice. Failed items retry up to `MAX_TRANSFER_ATTEMPTS`, then the run ends `partial` or `failed`.
- `app/scheduler/worker.py`: claims due incomes with `SKIP LOCKED`, runs cycles, retries pending items.
- `app/payments/`: `PaymentProvider` protocol with Paystack and mock adapters. Webhooks (`/v1/webhooks/paystack`) are HMAC-SHA512 verified.
- KYC: `app/kyc/` has a `KycProvider` protocol and a **Dojah** adapter. `POST /v1/verification/kyc` takes an 11-digit BVN and a Base64 selfie. It runs passive liveness, then a BVN-to-selfie face match. Only the last 4 BVN digits are stored; the selfie and full BVN are never saved. `KYC_PROVIDER=mock` gives a deterministic local provider for tests.
- Security: bcrypt passwords, 60-minute JWTs, CORS from `CORS_ORIGINS`, and an in-memory limit of 10 signup/login attempts per minute per IP (`AUTH_RATE_LIMIT_PER_MINUTE`).

## Deliverables
- OpenAPI: `api/openapi.json` (regenerate with `python scripts/export_openapi.py`) and Swagger UI at `/docs`.
- Postman: `docs/PaySplit.postman_collection.json` (regenerate with `python scripts/make_postman.py`). Set `base_url`, run **Signup** once; the token is saved to the `token` variable for the other requests.
- Demo script: `scripts/demo_walkthrough.py` (no extra packages), plus the curl walkthrough in `docs/curl_examples.md`.
- Migrations: `migrations/` with Alembic; the initial revision creates all tables.
- Tool choices: `docs/TOOL_CHOICES.md`.
- CI: `.github/workflows/ci.yml` runs ruff and pytest on every push.
