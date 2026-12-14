import os

os.environ["DATABASE_URL"] = "sqlite:///./test_paysplit.db"
os.environ["PAYMENT_PROVIDER"] = "mock"
os.environ["AUTO_MIGRATE"] = "false"  # tests create tables directly
os.environ["EMAIL_ENABLED"] = "false"
os.environ["ENVIRONMENT"] = "development"
os.environ["ALLOW_SIMULATED_PAYIN"] = "true"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.ratelimit import reset as reset_rate_limit  # noqa: E402
from app.db.session import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    reset_rate_limit()


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c
