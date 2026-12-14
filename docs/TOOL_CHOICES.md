# Tool choices

## Stack
- Python 3.12 + FastAPI. FastAPI builds the OpenAPI document from the same Pydantic models. Uvicorn serves the app.
- PostgreSQL (Neon) + SQLAlchemy 2.0. Money needs transactions and row locks. The scheduler claims rows with `FOR UPDATE SKIP LOCKED`.

## Schema
- Alembic migrations. The API runs `alembic upgrade head` on startup. A legacy database is stamped automatically.

## Money
- Integer kobo. Percent rules are basis points (1000 = 10%).
- Percent shares round down. The `remainder` rule takes the leftover.
- Every movement is a double-entry, append-only ledger row. Balances are derived, never stored.

## Auth
- bcrypt for passwords.
- JWT (60 min) with a session id. Logout revokes the session row.
- Password reset uses a random token; only its hash is stored, and it is single use.

## Payments
- Paystack (test/sandbox) plus a mock for tests.
- Paystack handles account resolve, transfer recipients, customers, dedicated accounts and transfers.
- Webhooks are verified with HMAC-SHA512. Transfer references are deterministic per item and attempt.

## KYC
- Dojah for Nigeria, with a mock for tests.
- Passive liveness first, then BVN-to-selfie match.
- The full BVN and selfie are never stored; only the last 4 BVN digits are saved.

## Email
- ZeptoMail SMTP (any SMTP server works).
- Emails are sent in a background thread; failures never block an API request or a pay cycle.

## Hosting
- Render (Docker) + Neon (Postgres). The render.yaml blueprint is used.
