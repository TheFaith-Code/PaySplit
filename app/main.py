import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models  # noqa: F401  (registers tables)
from app.api.v1 import auth, cycles, income, ledger, recipients, rules, verification, webhooks
from app.core.config import settings
from app.core.logging import setup_logging
from app.db.session import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    if settings.auto_migrate:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        command.upgrade(cfg, "head")
    else:
        Base.metadata.create_all(engine)
    if settings.embedded_worker:
        from app.scheduler.worker import loop
        threading.Thread(target=loop, daemon=True).start()
    yield


app = FastAPI(title="PaySplit API", version="1.0.0", lifespan=lifespan,
              description="Automatic salary splitting. Money is integer kobo; percent rules are basis points.")

_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins or ["*"], allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"])

for r in (auth, verification, recipients, rules, income, cycles, ledger, webhooks):
    app.include_router(r.router, prefix="/v1")


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}
