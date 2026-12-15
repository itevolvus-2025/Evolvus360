"""Daily, multi-worker-safe scheduler for leave accrual."""

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from app.core.config import get_settings
from app.database.session import SessionLocal
from app.services.attendance_reminder_service import get_reminder_timezone
from app.services.leave_service import accrue_privilege_leave

logger = logging.getLogger(__name__)
_ADVISORY_LOCK_KEY = 731948205


def _run_accrual_once() -> dict | None:
    """Run only while holding the PostgreSQL advisory lock across the job."""
    with SessionLocal() as db:
        bind = db.get_bind()
        if bind.dialect.name != "postgresql":
            logger.warning("Leave accrual scheduler requires PostgreSQL advisory locks; run skipped")
            return None

        # Hold this dedicated connection until the job completes so commits in
        # the accrual session cannot release the cross-worker lock.
        with bind.connect() as lock_connection:
            acquired = lock_connection.execute(
                text("SELECT pg_try_advisory_lock(:lock_key)"),
                {"lock_key": _ADVISORY_LOCK_KEY},
            ).scalar()
            if not acquired:
                logger.info("Leave accrual run skipped; another backend worker owns the scheduler lock")
                return None
            try:
                return accrue_privilege_leave(db)
            finally:
                lock_connection.execute(
                    text("SELECT pg_advisory_unlock(:lock_key)"),
                    {"lock_key": _ADVISORY_LOCK_KEY},
                )


async def leave_accrual_scheduler_loop() -> None:
    """Run daily at the configured local time; safe with multiple API workers."""
    while True:
        try:
            settings = get_settings()
            tz = get_reminder_timezone()
            now = datetime.now(tz)
            target = now.replace(
                hour=settings.leave_accrual_hour,
                minute=settings.leave_accrual_minute,
                second=0,
                microsecond=0,
            )
            if target <= now:
                target += timedelta(days=1)

            await asyncio.sleep(max(1.0, (target - datetime.now(tz)).total_seconds()))
            if not get_settings().leave_accrual_enabled:
                continue

            result = await asyncio.to_thread(_run_accrual_once)
            if result is not None:
                logger.info("Daily leave accrual completed: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily leave accrual scheduler failed")
            await asyncio.sleep(60.0)
