"""Transaction helpers for biometric mapping operations."""

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def commit_biometric_changes(db: Session, conflict_detail: str) -> None:
    """Commit biometric mapping changes or roll back with HTTP 409 on conflict."""
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, conflict_detail) from exc
    except Exception:
        db.rollback()
        raise
