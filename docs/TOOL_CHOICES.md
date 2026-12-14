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

## Authentication: bcrypt + short-lived JWT sessions
- Passwords use bcrypt. Access tokens last 60 minutes and carry a session id plus the user id.
- Every protected request checks the session row, so logout and password reset really revoke access instead of hoping the client forgets the token.
- Password reset uses a 32-byte random token. Only its SHA-256 hash is stored, it expires in 30 minutes, it is single use, and using it signs out every old session. The request endpoint answers the same for unknown emails, so it cannot be used to enumerate users.
- A small in-memory fixed-window limiter protects all auth endpoints. It needs no Redis. The limit is per API process, which is enough for one free instance; a multi-instance deploy should move the counter to Redis.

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
- `app/payments/base.py` defines a narrow `PaymentProvider` protocol: resolve an account, create a recipient, create a customer and dedicated account, initiate a transfer, and verify a transfer.
- The Paystack adapter sends NGN transfers with a unique reference. A duplicate-reference response triggers a status check instead of a blind retry. HTTP 5xx responses are treated as an unknown outcome, and the next pass calls `verify_transfer` before any new attempt, so an unknown outcome cannot become a double payment.
- Webhooks are verified with HMAC-SHA512 over the raw body and the amount must match the run item. Each transfer reference is deterministic per item and attempt, so a duplicate webhook cannot pay twice.
- The mock adapter is deterministic and needs no keys: accounts ending in `0000` fail, and a dedicated account is generated from the customer code.

## Collection account: Paystack dedicated NUBAN
- Salary must land in an account the product controls. The API creates a Paystack customer, then a dedicated account (`/customer`, `/dedicated_account`), and stores only the account number, bank, name and customer code.
- A `charge.success` webhook matches the receiving account number, records the pay-in once by its provider reference, credits the collection ledger account, and starts the split. A second pay-in in the same period is held, not split.
- `POST /v1/income/pay-in` simulates the same path for a sandbox demo. It is controlled by `ALLOW_SIMULATED_PAYIN` and should be turned off for a real launch.

## Notifications and email: in-app rows + ZeptoMail SMTP
- Each event writes a `Notification` row that the client can read, mark read, or list unread. This keeps a durable record even if email fails.
- Email goes through any SMTP server, configured for ZeptoMail on the `talentnation.ai` domain. Sending runs in a daemon thread with a timeout, so a slow mail server cannot block an API request or a pay cycle. `EMAIL_ENABLED=false` keeps tests and local runs silent.

## Verification tiers and limits
- Tier 0 (unverified) is blocked from recipients, income, rules and disbursement by a single `verified_user` dependency.
- Tier 1 (BVN + liveness) is capped per transfer and per cycle. The limits are checked when a rule is created, when an income changes, at preview, and again at run time. They live in `MAX_TRANSFER_KOBO` and `MAX_CYCLE_KOBO`, so they can change without a code edit.

## Verification (KYC): Dojah for Nigeria
- Dojah is a Nigerian identity provider with a passive liveness endpoint and a BVN-to-selfie match endpoint. Both are a single REST call, so no SDK is needed.
- `app/kyc/` defines a small `KycProvider` protocol. The Dojah adapter runs liveness first, then the BVN face match; a user becomes `verified` only when both checks pass.
- The full BVN and the selfie are never stored or logged. Only the last 4 BVN digits are saved, plus audit events with scores.
- `KYC_PROVIDER=mock` is a deterministic local provider (a spoofed image and a BVN ending in 000 fail) so tests and the demo need no network or credits.

## Browser access and abuse control
- CORS is enabled through `CORS_ORIGINS` (comma-separated, default `*`) so a web client in a browser can call the API. Authentication uses a bearer token, not cookies, so `allow_credentials` stays off.
- Auth endpoints are limited to 10 attempts per minute per IP. Webhooks require a valid HMAC-SHA512 signature, and every sensitive action (sign-in, KYC result, CRUD, pay-in, run, reset) writes an audit row with no secrets or full BVN.
- In production the API refuses to start with a short or default `JWT_SECRET`.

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
