from app import config
from app.db.database import SessionLocal, engine
from app.db.models import Base
from app.services.sandbox_quota import consume_sandbox_quota


def test_sandbox_quota_consumes_one_execution_then_blocks(monkeypatch):
    Base.metadata.create_all(bind=engine)
    monkeypatch.setattr(config, "ENVIRONMENT", "production")
    monkeypatch.setattr(config, "SANDBOX_MAX_DAILY_EXECUTIONS", 1)
    with SessionLocal() as db:
        assert consume_sandbox_quota(db, "quota-user") is True
        assert consume_sandbox_quota(db, "quota-user") is False
