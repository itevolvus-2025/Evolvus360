"""Add configurable leave management persistence."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "1f0a7c9d2e31"
down_revision: str | Sequence[str] | None = ("d4e5f6a7b8c9", "b7c8d9e0f1a2")
branch_labels = None
depends_on = None
J = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "leave_policies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("financial_year", sa.String(9), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=False),
        sa.Column("rules", J, nullable=False),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "name", "financial_year", "version", name="uq_leave_policy_version"
        ),
    )
    op.create_index(
        "ix_leave_policy_effective",
        "leave_policies",
        ["financial_year", "status", "effective_from", "effective_to"],
    )
    op.create_table(
        "employee_leave_balances",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.Uuid(),
            sa.ForeignKey("leave_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("leave_type", sa.String(50), nullable=False),
        sa.Column("opening", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("accrued", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("used", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("pending", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("adjustments", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "employee_id",
            "policy_id",
            "leave_type",
            name="uq_leave_balance_employee_policy_type",
        ),
    )
    op.create_index(
        "ix_leave_balance_employee", "employee_leave_balances", ["employee_id"]
    )
    op.create_table(
        "leave_applications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.Uuid(),
            sa.ForeignKey("leave_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("leave_type", sa.String(50), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("chargeable_days", sa.Numeric(6, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("approval_chain", J, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("rejection_remarks", sa.Text()),
        sa.Column("expired_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("chargeable_days > 0", name="ck_leave_days_positive"),
    )
    op.create_index(
        "ix_leave_app_employee_dates",
        "leave_applications",
        ["employee_id", "start_date", "end_date"],
    )
    op.create_index(
        "ix_leave_app_status_created", "leave_applications", ["status", "created_at"]
    )
    op.create_table(
        "leave_balance_transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "balance_id",
            sa.Uuid(),
            sa.ForeignKey("employee_leave_balances.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("leave_applications.id", ondelete="SET NULL"),
        ),
        sa.Column("transaction_type", sa.String(30), nullable=False),
        sa.Column("amount", sa.Numeric(8, 2), nullable=False),
        sa.Column("remarks", sa.Text()),
        sa.Column("idempotency_key", sa.String(180), nullable=False),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
        sa.UniqueConstraint("idempotency_key", name="uq_leave_transaction_idempotency"),
    )
    op.create_index(
        "ix_leave_tx_employee_created",
        "leave_balance_transactions",
        ["employee_id", "created_at"],
    )
    op.create_table(
        "leave_workflow_levels",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("approver_type", sa.String(30), nullable=False),
        sa.Column(
            "manager_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT")
        ),
        sa.Column("mandatory", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.UniqueConstraint(
            "sequence", "effective_from", name="uq_leave_workflow_sequence_effective"
        ),
    )
    op.create_index(
        "ix_leave_workflow_active",
        "leave_workflow_levels",
        ["enabled", "effective_from", "effective_to"],
    )
    op.create_table(
        "leave_application_status_history",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "application_id",
            sa.Uuid(),
            sa.ForeignKey("leave_applications.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "actor_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("remarks", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_leave_application_status_history_application_id",
        "leave_application_status_history",
        ["application_id"],
    )


def downgrade() -> None:
    op.drop_table("leave_application_status_history")
    op.drop_index("ix_leave_workflow_active", table_name="leave_workflow_levels")
    op.drop_table("leave_workflow_levels")
    op.drop_index(
        "ix_leave_tx_employee_created", table_name="leave_balance_transactions"
    )
    op.drop_table("leave_balance_transactions")
    op.drop_index("ix_leave_app_status_created", table_name="leave_applications")
    op.drop_index("ix_leave_app_employee_dates", table_name="leave_applications")
    op.drop_table("leave_applications")
    op.drop_index("ix_leave_balance_employee", table_name="employee_leave_balances")
    op.drop_table("employee_leave_balances")
    op.drop_index("ix_leave_policy_effective", table_name="leave_policies")
    op.drop_table("leave_policies")
