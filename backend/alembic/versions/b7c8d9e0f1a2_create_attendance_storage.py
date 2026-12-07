"""Create raw biometric punches and daily attendance summaries.

Revision ID: b7c8d9e0f1a2
Revises: a6e5b1c2d3f4
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "b7c8d9e0f1a2"
down_revision = "a6e5b1c2d3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "attendance_punches",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("biometric_employee_code", sa.String(100), nullable=False),
        sa.Column("punched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("punch_type", sa.String(10), nullable=True),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("source_event_id", sa.String(200), nullable=True),
        sa.Column("import_batch_id", sa.Uuid(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint("source IN ('biometric','manual','web','mobile')", name="attendance_punch_source"),
        sa.CheckConstraint("punch_type IS NULL OR punch_type IN ('IN','OUT')", name="attendance_punch_type"),
        sa.CheckConstraint("source != 'biometric' OR source_event_id IS NOT NULL", name="biometric_punch_event_id_required"),
        sa.UniqueConstraint("source", "source_event_id", name="uq_attendance_punch_source_event"),
    )
    op.create_index("ix_attendance_punch_employee_time", "attendance_punches", ["employee_id", "punched_at"])
    op.create_index("ix_attendance_punch_batch", "attendance_punches", ["import_batch_id"])

    op.create_table(
        "daily_attendance",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("first_in", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_out", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worked_minutes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("manual_override", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("adjustment_history", sa.JSON().with_variant(JSONB(), "postgresql"), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employee_employment_details.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint("worked_minutes >= 0", name="daily_attendance_minutes_nonnegative"),
        sa.CheckConstraint("last_out IS NULL OR first_in IS NULL OR last_out >= first_in", name="daily_attendance_times_valid"),
        sa.CheckConstraint("status IN ('present','absent','half_day','late','on_leave','holiday','week_off','incomplete')", name="daily_attendance_status"),
        sa.CheckConstraint("source IN ('biometric','manual','work_session','combined')", name="daily_attendance_source"),
        sa.UniqueConstraint("employee_id", "work_date", name="uq_daily_attendance_employee_date"),
    )
    op.create_index("ix_daily_attendance_work_date", "daily_attendance", ["work_date"])


def downgrade() -> None:
    op.drop_index("ix_daily_attendance_work_date", table_name="daily_attendance")
    op.drop_table("daily_attendance")
    op.drop_index("ix_attendance_punch_batch", table_name="attendance_punches")
    op.drop_index("ix_attendance_punch_employee_time", table_name="attendance_punches")
    op.drop_table("attendance_punches")
