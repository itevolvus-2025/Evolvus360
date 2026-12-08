"""In-process, idempotent leave jobs coordinated across PostgreSQL workers."""

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.services.leave_service import (
    expire_overdue,
    expire_overdue_wfh,
    process_policy_year_end,
    run_accruals,
)

logger = logging.getLogger(__name__)
_ADVISORY_LOCK_KEY = 5_136_022_771


def run_leave_job_cycle() -> dict[str, int]:
    """Run one daily cycle; PostgreSQL advisory lock elects one worker."""
    settings = get_settings()
    today = datetime.now(ZoneInfo(settings.company_timezone)).date()
    lock_session = SessionLocal()
    lock_acquired = False
    try:
        if lock_session.get_bind().dialect.name == "postgresql":
            lock_acquired = bool(
                lock_session.execute(
                    text("SELECT pg_try_advisory_lock(:key)"),
                    {"key": _ADVISORY_LOCK_KEY},
                ).scalar()
            )
            if not lock_acquired:
                return {"expired": 0, "wfh_expired": 0, "accrued": 0, "year_end": 0}
        with SessionLocal() as db:
            expired = expire_overdue(db)
        with SessionLocal() as db:
            wfh_expired = expire_overdue_wfh(db)
        with SessionLocal() as db:
            accrued = run_accruals(db, today)
        with SessionLocal() as db:
            year_end = process_policy_year_end(db, today)
        return {
            "expired": expired,
            "wfh_expired": wfh_expired,
            "accrued": accrued,
            "year_end": year_end,
        }
    finally:
        if lock_acquired:
            try:
                lock_session.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": _ADVISORY_LOCK_KEY},
                )
                lock_session.commit()
            except Exception:
                logger.exception("Failed to release leave scheduler lock")
        lock_session.close()


async def leave_scheduler_loop() -> None:
    """Run the leave cycle hourly; each job is idempotent within its period."""
    while True:
        try:
            result = await asyncio.to_thread(run_leave_job_cycle)
            logger.info("Leave scheduler cycle completed", extra=result)
        except Exception:
            logger.exception("Leave scheduler cycle failed")
        await asyncio.sleep(3600)
