import logging
import time
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import setup_logging
from app.db.session import Base, SessionLocal, engine
from app.models import CycleRun, Income, User
from app.payments import get_provider
from app.payments.base import PaymentProvider
from app.services import cycle_service
from app.services import ledger_service as ledger
from app.services.schedule import next_pay_date

log = logging.getLogger("worker")


def run_once(db: Session, provider: PaymentProvider, today: date | None = None) -> None:
    today = today or date.today()
    skipped: set[str] = set()
    while True:
        # One income per transaction; SKIP LOCKED makes several workers safe.
        stmt = select(Income).where(Income.active.is_(True), Income.next_run_date <= today)
        if skipped:
            stmt = stmt.where(Income.id.not_in(skipped))
        income = db.scalar(stmt.order_by(Income.next_run_date).limit(1).with_for_update(skip_locked=True))
        if not income:
            break
        try:
            user = db.get(User, income.user_id)
            if not user or user.kyc_status != "verified" or user.kyc_tier < 1:
                skipped.add(income.id)
                db.rollback()
                continue
            # Only split money that has actually arrived in the dedicated account.
            if ledger.balance(db, ledger.collection_account(income.user_id)) < income.amount:
                skipped.add(income.id)
                db.rollback()
                continue
            run = cycle_service.start_run(db, income, f"{income.next_run_date:%Y-%m}",
                                          amount=income.amount, trigger="schedule")
            cycle_service.execute_run(db, run, provider)
            income.next_run_date = next_pay_date(income.pay_day, income.next_run_date)
            db.commit()
        except Exception:
            db.rollback()
            skipped.add(income.id)
            log.exception("cycle failed for income %s", income.id)

    # Retry items that failed but have attempts left.
    runs = db.scalars(select(CycleRun).where(CycleRun.status == "processing").with_for_update(skip_locked=True)).all()
    for run in runs:
        cycle_service.execute_run(db, run, provider)
    db.commit()


def loop() -> None:
    provider = get_provider()
    while True:
        with SessionLocal() as db:
            try:
                run_once(db, provider)
            except Exception:
                db.rollback()
                log.exception("worker pass failed")
        time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    setup_logging()
    Base.metadata.create_all(engine)
    loop()
