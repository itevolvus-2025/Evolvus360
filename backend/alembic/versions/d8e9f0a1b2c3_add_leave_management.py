"""add versioned leave policies, balances, requests and ledger"""

# ruff: noqa: E501

import sqlalchemy as sa

from alembic import op

revision = "d8e9f0a1b2c3"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "leave_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("financial_year_start", sa.Date(), nullable=False),
        sa.Column("financial_year_end", sa.Date(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("leave_types", sa.JSON(), nullable=False),
        sa.Column("cl_annual_entitlement", sa.Numeric(7, 2), nullable=False),
        sa.Column("pl_eligibility_months", sa.Integer(), nullable=False),
        sa.Column("pl_working_days_per_credit", sa.Integer(), nullable=False),
        sa.Column("max_continuous_days", sa.Numeric(7, 2)),
        sa.Column("advance_notice_days", sa.Integer()),
        sa.Column("post_facto_deadline_days", sa.Integer()),
        sa.Column("cl_carry_forward", sa.Boolean(), nullable=False),
        sa.Column("pl_carry_forward_days", sa.Numeric(7, 2)),
        sa.Column("encashment_allowed", sa.Boolean(), nullable=False),
        sa.Column("encashment_approval_required", sa.Boolean(), nullable=False),
        sa.Column("lop_allowance_days", sa.Numeric(7, 2)),
        sa.Column("employee_categories", sa.JSON(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column(
            "changed_by_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("change_reason", sa.Text()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "financial_year_start", "version", name="uq_leave_policy_year_version"
        ),
    )
    op.create_table(
        "employee_leave_balances",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.Uuid(),
            sa.ForeignKey("leave_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("leave_type", sa.String(30), nullable=False),
        sa.Column("entitlement", sa.Numeric(7, 2), nullable=False),
        sa.Column("consumed", sa.Numeric(7, 2), nullable=False),
        sa.Column("pending", sa.Numeric(7, 2), nullable=False, server_default="0"),
        sa.Column("adjustments", sa.Numeric(7, 2), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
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
        "leave_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.Uuid(),
            sa.ForeignKey("leave_policies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("leave_type", sa.String(30), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Numeric(7, 2), nullable=False),
        sa.Column("half_day", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column(
            "applied_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("current_approval_level", sa.Integer(), nullable=False),
        sa.Column("total_approval_levels", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("days > 0", name="ck_leave_request_days_positive"),
    )
    op.add_column(
        "leave_requests",
        sa.Column(
            "project_manager_employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="SET NULL"),
        ),
    )
    op.add_column(
        "leave_requests",
        sa.Column(
            "reporting_manager_employee_id",
            sa.Uuid(),
            sa.ForeignKey("employee_employment_details.id", ondelete="SET NULL"),
        ),
    )
    op.add_column("leave_requests", sa.Column("cancellation_reason", sa.Text()))
    op.create_index(
        "ix_leave_request_employee_status", "leave_requests", ["employee_id", "status"]
    )
    op.create_index(
        "ix_leave_request_dates", "leave_requests", ["from_date", "to_date"]
    )
    op.create_table(
        "leave_approval_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("leave_requests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "approver_user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("approval_level", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("comments", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_leave_approval_history_request_id", "leave_approval_history", ["request_id"]
    )
    op.create_table(
        "leave_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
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
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("leave_requests.id", ondelete="RESTRICT"),
        ),
        sa.Column("transaction_type", sa.String(20), nullable=False),
        sa.Column("idempotency_key", sa.String(120), unique=True),
        sa.Column("days", sa.Numeric(7, 2), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("remarks", sa.Text()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_leave_transaction_employee_date",
        "leave_transactions",
        ["employee_id", "transaction_date"],
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""
            INSERT INTO public.permissions
              (id, permission_code, permission_name, module_name, description)
            VALUES
              (gen_random_uuid(), 'leave.self.view', 'View own leave', 'leave', 'View own leave balances and history'),
              (gen_random_uuid(), 'leave.request', 'Request leave', 'leave', 'Submit and cancel own leave requests'),
              (gen_random_uuid(), 'leave.admin.view', 'View leave management', 'leave', 'View employee leave records and statistics'),
              (gen_random_uuid(), 'leave.policy.manage', 'Manage leave policies', 'leave', 'Create versioned leave policies'),
              (gen_random_uuid(), 'leave.approvals.decide', 'Decide leave approvals', 'leave', 'Decide workflow-assigned requests')
            ON CONFLICT (permission_code) DO NOTHING
        """)
        op.execute("""
            INSERT INTO public.role_permissions (id, role_id, permission_id)
            SELECT gen_random_uuid(), r.id, p.id
            FROM public.roles r JOIN public.permissions p ON (
              (p.permission_code IN ('leave.self.view','leave.request') AND r.role_code NOT IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN'))
              OR (p.permission_code IN ('leave.admin.view','leave.policy.manage') AND r.role_code IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN'))
              OR (p.permission_code = 'leave.approvals.decide' AND r.is_active AND NOT r.is_deleted)
            )
            WHERE r.is_active AND NOT r.is_deleted
            ON CONFLICT (role_id, permission_id) DO NOTHING
        """)
        op.execute("""
            DELETE FROM public.role_permissions rp
            USING public.roles r, public.permissions p
            WHERE rp.role_id = r.id AND rp.permission_id = p.id
              AND r.role_code IN ('HR','HR_MANAGER','HR_ADMIN','HR_LEAD','HR_GENERALIST','HR_OPERATIONS')
              AND p.permission_code IN ('leave.admin.view','leave.policy.manage')
        """)
        op.execute("""
            DELETE FROM public.role_menus rm
            USING public.roles r, public.menus m
            WHERE rm.role_id=r.id AND rm.menu_id=m.id
              AND lower(m.menu_name)='leave management'
              AND r.role_code NOT IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')
        """)
        op.execute("""
            INSERT INTO public.role_menus (id, role_id, menu_id)
            SELECT gen_random_uuid(), r.id, m.id
            FROM public.roles r JOIN public.menus m ON lower(m.menu_name)='leave management'
            WHERE r.role_code IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')
              AND r.is_active AND NOT r.is_deleted
            ON CONFLICT (role_id, menu_id) DO NOTHING
        """)
        op.execute("""
            INSERT INTO public.role_menus (id, role_id, menu_id)
            SELECT gen_random_uuid(), r.id, m.id
            FROM public.roles r
            JOIN public.role_permissions rp ON rp.role_id=r.id
            JOIN public.permissions p ON p.id=rp.permission_id AND p.permission_code='leave.approvals.decide'
            JOIN public.menus m ON lower(m.menu_name)='approval hub'
            WHERE r.is_active AND NOT r.is_deleted
            ON CONFLICT (role_id, menu_id) DO NOTHING
        """)
        op.execute("""
            INSERT INTO public.role_menus (id, role_id, menu_id)
            SELECT gen_random_uuid(), r.id, m.id
            FROM public.roles r JOIN public.menus m ON lower(m.menu_name)='leave request'
            JOIN public.permissions p ON p.permission_code='leave.self.view'
            JOIN public.role_permissions rp ON rp.role_id=r.id AND rp.permission_id=p.id
            WHERE r.is_active AND NOT r.is_deleted
            ON CONFLICT (role_id, menu_id) DO NOTHING
        """)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "DELETE FROM public.role_permissions rp USING public.permissions p WHERE rp.permission_id=p.id AND p.permission_code LIKE 'leave.%'"
        )
        op.execute(
            "DELETE FROM public.permissions WHERE permission_code LIKE 'leave.%'"
        )
    op.drop_table("leave_transactions")
    op.drop_table("leave_approval_history")
    op.drop_column("leave_requests", "cancellation_reason")
    op.drop_column("leave_requests", "reporting_manager_employee_id")
    op.drop_column("leave_requests", "project_manager_employee_id")
    op.drop_table("leave_requests")
    op.drop_table("employee_leave_balances")
    op.drop_table("leave_policies")
