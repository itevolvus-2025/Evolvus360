"""Recognize the deployed database revision missing from this checkout.

Revision ID: 4dd802a139be
Revises: d4e5f6a7b8c9

The local database already contains the HRMS schema and project permission
grants introduced through d4e5f6a7b8c9. Its version table records this
deployed revision, but the original migration source is unavailable here.
This marker prevents re-running earlier schema changes against that database.
"""

from collections.abc import Sequence

revision: str = "4dd802a139be"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The deployed database already has this revision's changes."""


def downgrade() -> None:
    raise RuntimeError("Forward-only compatibility marker for deployed database")
