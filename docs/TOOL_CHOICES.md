# Tool choices
- **Python 3.12 + FastAPI**: fastest path to a typed API; OpenAPI spec and Swagger UI come free from the Pydantic models.
- **SQLAlchemy 2.0 + Postgres**: `SELECT ... FOR UPDATE SKIP LOCKED` lets several workers claim due cycles safely; unique constraints enforce idempotency. SQLite is used in tests only.
- **Integer kobo + basis points**: no floats anywhere near money; the split engine guarantees sum(allocations) + unallocated == income.
- **Double-entry append-only ledger**: balances are derived, every movement is auditable, reversals are new entries.
- **Provider interface (Paystack sandbox + mock)**: real sandbox for the demo, deterministic mock for tests; swapping providers touches one file.
- **Render + Neon (free)**: Docker deploy; `EMBEDDED_WORKER=true` runs the scheduler inside the API since free tiers have no background worker.
- **pytest, ruff, GitHub Actions**: unit tests on the pure engine, e2e tests on the full cycle, CI on every push.
