"""Add worked_seconds to daily_attendance and duration_seconds to work_sessions.

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
"""

from alembic import op
import sqlalchemy as sa

revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "daily_attendance",
        sa.Column("worked_seconds", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "daily_attendance_seconds_nonnegative",
        "daily_attendance",
        "worked_seconds >= 0",
    )

    op.add_column(
        "work_sessions",
        sa.Column("duration_seconds", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "work_session_duration_seconds_nonnegative",
        "work_sessions",
        "duration_seconds >= 0",
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            UPDATE work_sessions
            SET duration_seconds = CASE
                WHEN ended_at IS NOT NULL AND ended_at >= started_at
                    THEN GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (ended_at - started_at)))::integer)
                ELSE GREATEST(0, duration_minutes * 60)
            END
            """
        )
        op.execute(
            """
            UPDATE daily_attendance
            SET worked_seconds = CASE
                WHEN first_in IS NOT NULL AND last_out IS NOT NULL AND last_out >= first_in
                     AND worked_minutes > 0
                     AND FLOOR(EXTRACT(EPOCH FROM (last_out - first_in)) / 60)::integer = worked_minutes
                    THEN GREATEST(0, FLOOR(EXTRACT(EPOCH FROM (last_out - first_in)))::integer)
                ELSE GREATEST(0, worked_minutes * 60)
            END
            """
        )
    else:
        op.execute("UPDATE work_sessions SET duration_seconds = MAX(0, duration_minutes * 60)")
        op.execute("UPDATE daily_attendance SET worked_seconds = MAX(0, worked_minutes * 60)")


def downgrade() -> None:
    op.drop_constraint(
        "work_session_duration_seconds_nonnegative",
        "work_sessions",
        type_="check",
    )
    op.drop_column("work_sessions", "duration_seconds")
    op.drop_constraint(
        "daily_attendance_seconds_nonnegative",
        "daily_attendance",
        type_="check",
    )
    op.drop_column("daily_attendance", "worked_seconds")
