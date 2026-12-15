"""Manually run the idempotent CL and PL accrual job.

The API lifespan schedules it daily by default. This command is for manual
execution or use with an external scheduler when the built-in job is disabled.
"""

import logging

from app.database.session import SessionLocal
from app.services.leave_service import accrue_privilege_leave

logger = logging.getLogger(__name__)


def main() -> None:
    try:
        with SessionLocal() as db:
            result = accrue_privilege_leave(db)
            logger.info("Leave accrual completed", extra={**result, "event": "leave_accrual_completed"})
    except Exception:
        logger.exception("Leave accrual failed", extra={"event": "leave_accrual_failed"})
        raise


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
