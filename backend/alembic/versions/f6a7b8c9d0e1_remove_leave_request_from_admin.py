"""Remove employee leave-request access from the Admin role."""

from alembic import op


revision = "f6a7b8c9d0e1"
down_revision = "e4f5a6b7c8d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM public.role_permissions rp
        USING public.roles r, public.permissions p
        WHERE rp.role_id = r.id
          AND rp.permission_id = p.id
          AND upper(trim(r.role_code)) = 'ADMIN'
          AND p.permission_code IN ('leave.self.view', 'leave.request')
        """
    )
    op.execute(
        """
        DELETE FROM public.role_menus rm
        USING public.roles r, public.menus m
        WHERE rm.role_id = r.id
          AND rm.menu_id = m.id
          AND upper(trim(r.role_code)) = 'ADMIN'
          AND lower(trim(m.menu_name)) = 'leave request'
        """
    )
    op.execute(
        """
        UPDATE public.roles
        SET permissions = COALESCE(permissions, '[]'::jsonb)
            - 'leave.self.view' - 'leave.request'
        WHERE upper(trim(role_code)) = 'ADMIN'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        INSERT INTO public.role_permissions (id, role_id, permission_id)
        SELECT gen_random_uuid(), r.id, p.id
        FROM public.roles r
        JOIN public.permissions p
          ON p.permission_code IN ('leave.self.view', 'leave.request')
        WHERE upper(trim(r.role_code)) = 'ADMIN'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO public.role_menus (id, role_id, menu_id)
        SELECT gen_random_uuid(), r.id, m.id
        FROM public.roles r
        JOIN public.menus m ON lower(trim(m.menu_name)) = 'leave request'
        WHERE upper(trim(r.role_code)) = 'ADMIN'
        ON CONFLICT (role_id, menu_id) DO NOTHING
        """
    )
    op.execute(
        """
        UPDATE public.roles r
        SET permissions = (
            SELECT COALESCE(jsonb_agg(to_jsonb(permission_code) ORDER BY permission_code), '[]'::jsonb)
            FROM (
                SELECT DISTINCT permission_code
                FROM jsonb_array_elements_text(COALESCE(r.permissions, '[]'::jsonb)) AS current(permission_code)
                UNION SELECT 'leave.self.view'
                UNION SELECT 'leave.request'
            ) AS restored
        )
        WHERE upper(trim(r.role_code)) = 'ADMIN'
        """
    )
