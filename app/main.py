import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app import models  # noqa: F401  (registers tables)
from app.api.v1 import audit, auth, cycles, income, ledger, notifications, recipients, rules, verification, wallets, webhooks
from app.core.config import settings
from app.core.logging import setup_logging
from app.db.session import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    if settings.environment == "production":
        if len(settings.jwt_secret) < 32 or settings.jwt_secret == "dev-secret-change-me":
            raise RuntimeError("JWT_SECRET must be at least 32 characters in production")
    if settings.auto_migrate:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        # A database made before Alembic existed has no version row but does have tables.
        # Stamp the initial revision first so the later revisions can apply safely.
        if not _alembic_version_exists() and _table_exists("users"):
            command.stamp(cfg, "3f173c5aed66")
        command.upgrade(cfg, "head")
    else:
        Base.metadata.create_all(engine)
    if settings.embedded_worker:
        from app.scheduler.worker import loop
        threading.Thread(target=loop, daemon=True).start()
    yield


TAGS = [
    {"name": "auth", "description": "Sign up, sign in, sessions, password reset."},
    {"name": "verification", "description": "BVN + liveness KYC. Disbursement stays blocked until verified."},
    {"name": "recipients", "description": "Beneficiaries: bank accounts and savings pots."},
    {"name": "wallets", "description": "Internal savings wallets."},
    {"name": "rules", "description": "Split rules: fixed kobo, percent basis points, or remainder."},
    {"name": "income", "description": "Income source, dedicated collection account and sandbox pay-ins."},
    {"name": "cycles", "description": "Split runs and receipts."},
    {"name": "ledger", "description": "Append-only entries, balances and statements."},
    {"name": "notifications", "description": "In-app notifications for completed, failed and verified events."},
    {"name": "audit", "description": "Sensitive actions recorded for each account."},
    {"name": "webhooks", "description": "Signature-verified provider callbacks."},
]

app = FastAPI(
    title="PaySplit API", version="1.1.0", lifespan=lifespan, openapi_tags=TAGS,
    description=(
        "Automatic salary splitting. Amounts are integer kobo; percent rules are basis points. "
        "Salary lands in a dedicated collection account; a verified pay-in triggers the split. "
        "All money movements are double-entry ledger rows. See the repository README for the flow."
    ),
)

_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins or ["*"], allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])

for r in (auth, verification, recipients, wallets, rules, income, cycles, ledger, notifications,
          audit, webhooks):
    app.include_router(r.router, prefix="/v1")


def _alembic_version_exists() -> bool:
    with engine.connect() as conn:
        return engine.dialect.has_table(conn, "alembic_version")


def _table_exists(name: str) -> bool:
    with engine.connect() as conn:
        return engine.dialect.has_table(conn, name)


@app.get("/health", tags=["meta"])
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:
        return JSONResponse({"status": "degraded", "database": "unavailable"}, status_code=503)
