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

## Approach
- `app/engine/split.py`: pure split logic. Rule kinds: `percent` (basis points), `fixed` (kobo), `remainder`. Over-allocation is rejected when rules are created and again at run time.
- `app/services/ledger_service.py`: double-entry, append-only; balances derived.
- `app/services/cycle_service.py`: one `CycleRun` per (income, period), one `RunItem` per rule. Transfer references are deterministic per item and attempt, so retries and duplicate webhooks cannot pay twice. Failed items retry up to `MAX_TRANSFER_ATTEMPTS`, then the run ends `partial` or `failed`.
- `app/scheduler/worker.py`: claims due incomes with `SKIP LOCKED`, runs cycles, retries pending items.
- `app/payments/`: `PaymentProvider` protocol with Paystack and mock adapters. Webhooks (`/v1/webhooks/paystack`) are HMAC-SHA512 verified.
- KYC is a stub (format check, stores last 4 digits only). Plug a real BVN/NIN provider into `verification.py`.

See `docs/curl_examples.md` for a full walkthrough and `api/openapi.json` for the spec.
