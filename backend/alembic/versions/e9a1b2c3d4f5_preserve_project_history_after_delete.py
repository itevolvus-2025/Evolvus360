"""Allow project deletion while retaining assignment history rows.

Revision ID: e9a1b2c3d4f5
Revises: 4dd802a139be
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9a1b2c3d4f5"
down_revision: str | Sequence[str] | None = "4dd802a139be"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "fk_project_assignment_history_project_id_projects",
        "project_assignment_history",
        type_="foreignkey",
        schema="public",
    )
    op.alter_column(
        "project_assignment_history",
        "project_id",
        existing_type=sa.Uuid(),
        nullable=True,
        schema="public",
    )
    op.create_foreign_key(
        "fk_project_assignment_history_project_id_projects",
        "project_assignment_history",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
        source_schema="public",
        referent_schema="public",
    )


def downgrade() -> None:
    # Cannot safely restore NOT NULL/RESTRICT after projects have been deleted.
    raise RuntimeError("Forward-only: deleted project history cannot be reattached")
