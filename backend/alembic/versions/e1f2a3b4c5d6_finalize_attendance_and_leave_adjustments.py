"""add attendance finalization and leave balance adjustment audit"""

from alembic import op
import sqlalchemy as sa

revision = "e1f2a3b4c5d6"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical installs may already have the earlier leave migration. Grant
    # the visible admin menu explicitly, independent of role-name assumptions.
    op.execute("""
        INSERT INTO public.role_menus (id, role_id, menu_id)
        SELECT gen_random_uuid(), r.id, m.id
        FROM public.roles r CROSS JOIN public.menus m
        WHERE upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')
          AND lower(m.menu_name) = 'leave management'
          AND r.is_active AND NOT r.is_deleted
        ON CONFLICT (role_id, menu_id) DO NOTHING
    """)
    op.execute("""
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r CROSS JOIN public.permissions p
        WHERE upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')
          AND p.permission_code IN ('leave.admin.view','leave.policy.manage')
          AND r.is_active AND NOT r.is_deleted
          AND p.is_active AND NOT p.is_deleted
        ON CONFLICT (role_id, permission_id) DO NOTHING
    """)
    op.execute("""
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r CROSS JOIN public.permissions p
        WHERE upper(r.role_code) = 'ADMIN'
          AND p.permission_code IN ('leave.admin.view','leave.policy.manage')
          AND r.is_active AND NOT r.is_deleted
        ON CONFLICT (role_id, permission_id) DO NOTHING
    """)
    op.add_column("leave_requests", sa.Column("requires_management_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("leave_requests", sa.Column("post_facto", sa.Boolean(), server_default=sa.text("false"), nullable=False))
    op.add_column("leave_requests", sa.Column("written_approval_reference", sa.String(500), nullable=True))
    op.add_column("leave_requests", sa.Column("management_approver_employee_id", sa.Uuid(), sa.ForeignKey("employee_employment_details.id", ondelete="SET NULL"), nullable=True))
    op.add_column("daily_attendance", sa.Column("finalized_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.add_column("daily_attendance", sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "leave_balance_adjustments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), sa.ForeignKey("employee_employment_details.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("balance_id", sa.Uuid(), sa.ForeignKey("employee_leave_balances.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("admin_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("previous_balance", sa.Numeric(7, 2), nullable=False),
        sa.Column("adjustment_amount", sa.Numeric(7, 2), nullable=False),
        sa.Column("new_balance", sa.Numeric(7, 2), nullable=False),
        sa.Column("adjustment_type", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_leave_adjustment_idempotency"),
    )
    op.add_column("leave_transactions", sa.Column("adjustment_id", sa.Uuid(), sa.ForeignKey("leave_balance_adjustments.id", ondelete="RESTRICT"), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM public.role_menus rm USING public.roles r, public.menus m WHERE rm.role_id=r.id AND rm.menu_id=m.id AND upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') AND lower(m.menu_name)='leave management'")
    op.execute("DELETE FROM public.role_permissions rp USING public.roles r, public.permissions p WHERE rp.role_id=r.id AND rp.permission_id=p.id AND upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') AND p.permission_code IN ('leave.admin.view','leave.policy.manage')")
    op.drop_column("leave_transactions", "adjustment_id")
    op.drop_table("leave_balance_adjustments")
    op.drop_column("daily_attendance", "finalized_at")
    op.drop_column("daily_attendance", "finalized_by_user_id")
    op.drop_column("leave_requests", "written_approval_reference")
    op.drop_column("leave_requests", "management_approver_employee_id")
    op.drop_column("leave_requests", "post_facto")
    op.drop_column("leave_requests", "requires_management_approval")
