"""add configurable CL service eligibility period"""

import sqlalchemy as sa

from alembic import op

revision = "c2d3e4f5a6b7"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().as_sql:
        op.execute(
            "ALTER TABLE leave_policies ADD COLUMN IF NOT EXISTS "
            "cl_eligibility_months INTEGER DEFAULT '3' NOT NULL"
        )
        return
    existing = {
        column["name"]
        for column in sa.inspect(op.get_bind()).get_columns("leave_policies")
    }
    if "cl_eligibility_months" not in existing:
        op.add_column(
            "leave_policies",
            sa.Column(
                "cl_eligibility_months",
                sa.Integer(),
                server_default="3",
                nullable=False,
            ),
        )


def downgrade() -> None:
    # Keep the compatibility column: it may have predated this revision on a
    # schema that was repaired before its Alembic version was advanced.
    pass
