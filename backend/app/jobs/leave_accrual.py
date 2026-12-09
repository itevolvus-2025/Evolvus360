"""Run the idempotent PL accrual job from the deployment scheduler.

Schedule with the organization's scheduler after attendance finalization, e.g.
`python -m app.jobs.leave_accrual`.
"""

import logging

from app.database.session import SessionLocal
from app.services.leave_service import accrue_privilege_leave

logger = logging.getLogger(__name__)


def main() -> None:
    try:
        with SessionLocal() as db:
            result = accrue_privilege_leave(db)
            logger.info("PL accrual completed", extra={**result, "event": "pl_accrual_completed"})
    except Exception:
        logger.exception("PL accrual failed", extra={"event": "pl_accrual_failed"})
        raise


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
