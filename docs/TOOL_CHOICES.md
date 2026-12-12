# Tool choices

What I used, and why.

## Language and framework: Python 3.12 + FastAPI
- FastAPI gives a typed, async API and builds the OpenAPI document from the same Pydantic models. I did not write the spec by hand, so it cannot drift from the code.
- Python lets me write the split engine as a pure function and test it in milliseconds.
- Uvicorn serves the app. Gunicorn with Uvicorn workers is an option, but the free tier does not need it.

## Database: PostgreSQL + SQLAlchemy 2.0
- Money needs transactions and row locks. The scheduler claims due rows with `SELECT ... FOR UPDATE SKIP LOCKED`, so two workers never run the same cycle.
- Unique constraints on `(income_id, period)` and on transfer references enforce idempotency in the database, not only in code.
- SQLite is the default for local runs and tests. It is close enough for the logic, but it does not support `SKIP LOCKED`; production uses Postgres.

## Schema changes: Alembic migrations
- Tables are no longer created with `create_all` in production. The API runs `alembic upgrade head` on startup, and `migrations/versions/` holds the schema history.
- Tests set `AUTO_MIGRATE=false` and build a fresh SQLite schema directly.

## Money representation: integer kobo + basis points
- No floats anywhere. Every amount is an integer in kobo (1 NGN = 100 kobo). Percent rules use basis points (1000 = 10%).
- Rounding is deterministic: percent shares round down, and the `remainder` rule takes what is left. The engine asserts that the sum of all allocations plus the unallocated part equals the income exactly.

## Record keeping: double-entry, append-only ledger
- Every movement writes two entries (debit and credit). Balances are derived from entries, never stored as a mutable number.
- Reversals are new entries, so history is never rewritten and every naira is traceable.

## Scheduling: worker loop in the API process
- A small loop polls for due incomes, runs the cycle, and retries failed transfers with backoff.
- On free hosting there is no separate worker service, so `EMBEDDED_WORKER=true` runs the loop inside the API process. Database row locks (`SKIP LOCKED`) and the unique cycle constraint keep runs safe, but running more than one API instance with the embedded worker is not recommended. A separate worker process is used locally and in Docker Compose.

## Payments: provider interface with Paystack and a mock
- `app/payments/base.py` defines a narrow `PaymentProvider` protocol: initiate a transfer, and read its status.
- Paystack is used for the real sandbox demo. A deterministic mock is used in tests and local runs.
- Webhooks are verified with HMAC-SHA512 over the raw body. Each transfer reference is deterministic per item and attempt, so a duplicate webhook cannot pay twice.

## Verification (KYC): stub behind an interface
- The endpoint checks the BVN format and stores only the last 4 digits. This is clearly marked as a stub.
- A real provider (for example Prembly or Dojah) plugs into `app/api/v1/verification.py` without changing the rest of the app.

## Browser access and abuse control
- CORS is enabled through `CORS_ORIGINS` (comma-separated, default `*`) so a web client in a browser can call the API.
- Signup and login are limited to 10 attempts per minute per IP by a small in-memory fixed-window limiter. It needs no Redis. The limit is per API process, which is enough for one free instance; a multi-instance deploy should move the counter to Redis.

## Testing and CI
- pytest: unit tests on the pure split engine, and end-to-end tests that call the API and walk a full cycle, retries, and webhook reversal.
- ruff for lint. GitHub Actions runs both on every push.

## Hosting: Render (Docker) + Neon (Postgres)
- Both have usable free tiers. Render builds the `Dockerfile` from `render.yaml`; Neon gives a serverless Postgres connection string.
- Render's free web service sleeps when idle, so the first request can be slow. This is acceptable for a demo.

## Alternatives I did not choose
- Django: heavier, and its admin and ORM did not add value for a JSON-only API.
- Node/TypeScript: equally good, but Python keeps the money math and tests simple and I write it faster.
- Storing balances as columns: fast, but it hides errors. Derived balances from a ledger are the point of the product.
- Celery/Redis: correct for large scale, but a free deployment has no Redis and the traffic is one cycle per user per month.
