"""Create work_sessions and work_session_otps tables.

Revision ID: c9d0e1f2a3b4
Revises: b7c8d9e0f1a2
"""

from alembic import op
import sqlalchemy as sa

revision = "c9d0e1f2a3b4"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=True),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("location", sa.String(40), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("location IN ('Office','Work from Home','Client Site')", name="work_session_location_valid"),
        sa.CheckConstraint("status IN ('Running','Completed','Auto-Closed')", name="work_session_status_valid"),
        sa.CheckConstraint("duration_minutes >= 0", name="work_session_duration_nonnegative"),
    )
    op.create_index(
        "uq_work_sessions_one_running",
        "work_sessions",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'Running'"),
        sqlite_where=sa.text("status = 'Running'"),
    )
    op.create_index("ix_work_sessions_user_date", "work_sessions", ["user_id", "work_date"])
    op.create_index("ix_work_sessions_employee_date", "work_sessions", ["employee_id", "work_date"])

    op.create_table(
        "work_session_otps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("location", sa.String(40), nullable=True),
        sa.Column("otp_hash", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.CheckConstraint("mode IN ('start','stop')", name="work_session_otp_mode_valid"),
    )
    op.create_index("ix_work_session_otps_user_mode", "work_session_otps", ["user_id", "mode"])


def downgrade() -> None:
    op.drop_index("ix_work_session_otps_user_mode", table_name="work_session_otps")
    op.drop_table("work_session_otps")
    op.drop_index("ix_work_sessions_employee_date", table_name="work_sessions")
    op.drop_index("ix_work_sessions_user_date", table_name="work_sessions")
    op.drop_index("uq_work_sessions_one_running", table_name="work_sessions")
    op.drop_table("work_sessions")
