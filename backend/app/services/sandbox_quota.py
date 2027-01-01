from datetime import date

from sqlalchemy.orm import Session

from app import config
from app.db.models import SandboxUsage


def consume_sandbox_quota(db: Session, user_id: str) -> bool:
    if not config.is_production():
        return True
    today = date.today()
    usage = db.get(SandboxUsage, (user_id, today))
    if usage is None:
        usage = SandboxUsage(user_id=user_id, usage_date=today, executions=0)
        db.add(usage)
    if usage.executions >= config.SANDBOX_MAX_DAILY_EXECUTIONS:
        return False
    usage.executions += 1
    db.commit()
    return True
