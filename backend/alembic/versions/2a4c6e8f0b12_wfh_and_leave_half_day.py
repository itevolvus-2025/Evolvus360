"""Add separate WFH requests/attendance and half-day shift to leave requests."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "2a4c6e8f0b12"
down_revision: str | Sequence[str] | None = "1f0a7c9d2e31"
branch_labels = None
depends_on = None
J = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column("leave_applications", sa.Column("half_day_period", sa.String(20)))
    op.create_check_constraint(
        "leave_half_day_period_valid",
        "leave_applications",
        "half_day_period IS NULL OR half_day_period IN ('FIRST_HALF', 'SECOND_HALF')",
    )
    op.create_table(
        "wfh_applications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("request_period", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("approval_chain", J, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("expired_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("end_date >= start_date", name="wfh_dates_valid"),
        sa.CheckConstraint(
            "request_period IN ('FULL_DAY', 'FIRST_HALF', 'SECOND_HALF')",
            name="wfh_request_period_valid",
        ),
        sa.CheckConstraint(
            "request_period = 'FULL_DAY' OR start_date = end_date",
            name="wfh_half_day_single_date",
        ),
    )
    op.create_index(
        "ix_wfh_app_employee_dates",
        "wfh_applications",
        ["employee_id", "start_date", "end_date"],
    )
    op.create_index(
        "ix_wfh_app_status_created", "wfh_applications", ["status", "created_at"]
    )
    op.create_table(
        "wfh_application_status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("wfh_applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("remarks", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_wfh_application_status_history_application_id",
        "wfh_application_status_history",
        ["application_id"],
    )
    op.create_table(
        "wfh_attendance",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("wfh_applications.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("request_period", sa.String(20), nullable=False),
        sa.Column(
            "approved_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("remarks", sa.Text()),
        sa.UniqueConstraint(
            "employee_id", "work_date", name="uq_wfh_attendance_employee_date"
        ),
        sa.UniqueConstraint(
            "application_id", "work_date", name="uq_wfh_attendance_application_date"
        ),
        sa.CheckConstraint(
            "request_period IN ('FULL_DAY', 'FIRST_HALF', 'SECOND_HALF')",
            name="wfh_attendance_period_valid",
        ),
    )
    op.create_index("ix_wfh_attendance_work_date", "wfh_attendance", ["work_date"])


def downgrade() -> None:
    op.drop_index("ix_wfh_attendance_work_date", table_name="wfh_attendance")
    op.drop_table("wfh_attendance")
    op.drop_index(
        "ix_wfh_application_status_history_application_id",
        table_name="wfh_application_status_history",
    )
    op.drop_table("wfh_application_status_history")
    op.drop_index("ix_wfh_app_status_created", table_name="wfh_applications")
    op.drop_index("ix_wfh_app_employee_dates", table_name="wfh_applications")
    op.drop_table("wfh_applications")
    op.drop_constraint(
        "leave_half_day_period_valid",
        "leave_applications",
        type_="check",
    )
    op.drop_column("leave_applications", "half_day_period")
