"""Separate sidebar menu assignments from normalized role permissions.

Revision ID: f1a2b3c4d5e6
Revises: e9a1b2c3d4f5
"""

from collections.abc import Sequence
import json

import sqlalchemy as sa
from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | Sequence[str] | None = "e9a1b2c3d4f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MENUS = [
    ("Dashboard", 1),
    ("Role Management", 2),
    ("User Management", 3),
    ("Approval Hub", 4),
    ("Project Management", 5),
    ("Leave Request", 6),
    ("Leave Management", 7),
    ("My Attendance", 8),
    ("Employee Attendance", 9),
    ("Session Management", 10),
    ("Reports", 11),
]

LEGACY_PERMISSION_MAP = {
    "Dashboard": ["reports.view"],
    "Role Management": ["roles.manage", "permissions.manage"],
    "User Management": ["employees.view"],
    "Approval": ["employees.approvals.view"],
    "Project": ["projects.view"],
    "Leave Request": ["employees.self.view"],
    "Leave Management": ["employees.view"],
    "Attendance Management": ["employees.view"],
    "Employee Attendance": ["employees.view"],
    "My Attendance": ["employees.self.view"],
    "Session Management": ["employees.self.view"],
}

LEGACY_ROLE_MENUS = {
    "EMPLOYEE": [
        "Dashboard",
        "Project Management",
        "Leave Request",
        "Leave Management",
    ],
    "FINANNCE": [
        "User Management",
        "Leave Management",
        "Employee Attendance",
        "Leave Request",
    ],
    "HR": [
        "Role Management",
        "Dashboard",
        "User Management",
        "Approval Hub",
        "Leave Management",
        "Session Management",
        "Employee Attendance",
        "My Attendance",
    ],
    "IT": [
        "User Management",
        "Leave Management",
        "Employee Attendance",
        "Leave Request",
    ],
    "TESTING": [
        "User Management",
        "Leave Management",
        "Employee Attendance",
        "Leave Request",
    ],
    "VENDOR": [
        "User Management",
        "Leave Management",
        "Employee Attendance",
        "Leave Request",
    ],
}


def upgrade() -> None:
    connection = op.get_bind()
    if op.get_context().as_sql:
        for name, sequence in MENUS:
            connection.execute(sa.text("INSERT INTO public.menus (id, menu_name, menu_icon_svg, seq_no) VALUES (gen_random_uuid(), :name, '<svg viewBox=\"0 0 20 20\" xmlns=\"http://www.w3.org/2000/svg\"><circle cx=\"10\" cy=\"10\" r=\"7\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"1.5\"/></svg>', :seq) ON CONFLICT (menu_name) DO UPDATE SET seq_no=EXCLUDED.seq_no"), {"name": name, "seq": sequence})
        connection.execute(sa.text("UPDATE public.roles r SET permissions = COALESCE((SELECT jsonb_agg(DISTINCT p.permission_code) FROM public.permissions p WHERE p.is_active AND NOT p.is_deleted AND (upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') OR p.permission_code = ANY(ARRAY(SELECT jsonb_array_elements_text(COALESCE(r.permissions,'[]'::jsonb)))) OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(COALESCE(r.permissions,'[]'::jsonb)) v WHERE v.value = ANY(CASE WHEN p.permission_code='reports.view' THEN ARRAY['Dashboard'] WHEN p.permission_code='employees.view' THEN ARRAY['User Management','Leave Management','Attendance Management','Employee Attendance'] WHEN p.permission_code='employees.self.view' THEN ARRAY['Leave Request','My Attendance','Session Management'] WHEN p.permission_code='projects.view' THEN ARRAY['Project'] ELSE ARRAY[]::text[] END))), '[]'::jsonb)"))
        connection.execute(sa.text("DELETE FROM public.role_permissions"))
        connection.execute(sa.text("INSERT INTO public.role_permissions (id,role_id,permission_id) SELECT gen_random_uuid(),r.id,p.id FROM public.roles r CROSS JOIN public.permissions p WHERE p.is_active AND NOT p.is_deleted AND p.permission_code = ANY(ARRAY(SELECT jsonb_array_elements_text(COALESCE(r.permissions,'[]'::jsonb))))"))
        connection.execute(sa.text("INSERT INTO public.role_menus (id,role_id,menu_id) SELECT gen_random_uuid(),r.id,m.id FROM public.roles r CROSS JOIN public.menus m WHERE upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN') AND r.is_active AND NOT r.is_deleted ON CONFLICT (role_id,menu_id) DO NOTHING"))
        return
    for name, sequence in MENUS:
        connection.execute(
            sa.text("""
            INSERT INTO public.menus (id, menu_name, menu_icon_svg, seq_no)
            VALUES (gen_random_uuid(), :name, '<svg viewBox="0 0 20 20" xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="7" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>', :seq)
            ON CONFLICT (menu_name) DO UPDATE SET seq_no = EXCLUDED.seq_no
        """),
            {"name": name, "seq": sequence},
        )

    permission_codes = [
        row[0]
        for row in connection.execute(
            sa.text(
                "SELECT permission_code FROM public.permissions WHERE is_active AND NOT is_deleted"
            )
        ).all()
    ]
    super_admin_permissions = sorted(set(permission_codes))
    valid_codes = set(permission_codes)
    role_rows = (
        connection.execute(
            sa.text("SELECT id, role_code, permissions FROM public.roles")
        )
        .mappings()
        .all()
    )
    normalized_roles = []
    menu_ids = dict(
        connection.execute(sa.text("SELECT menu_name, id FROM public.menus")).all()
    )
    role_menu_rows = []
    for role in role_rows:
        role_code = role["role_code"].upper()
        raw = role["permissions"] if isinstance(role["permissions"], list) else []
        if role_code in {
            "SUPER_ADMIN",
            "SUPERADMIN",
            "SUPER_ADMINISTRATOR",
            "SYSTEM_ADMIN",
            "ADMIN",
        }:
            codes = super_admin_permissions
        else:
            codes = sorted(
                {
                    code
                    for value in raw
                    for code in (
                        [value]
                        if value in valid_codes
                        else LEGACY_PERMISSION_MAP.get(value, [])
                    )
                    if code in valid_codes
                }
            )
        normalized_roles.append((role["id"], codes))
        if role_code in {
            "SUPER_ADMIN",
            "SUPERADMIN",
            "SUPER_ADMINISTRATOR",
            "SYSTEM_ADMIN",
            "ADMIN",
        }:
            assigned_menu_names = [name for name, _ in MENUS]
        else:
            assigned_menu_names = LEGACY_ROLE_MENUS.get(role_code, [])
        role_menu_rows.extend(
            (role["id"], menu_ids[name])
            for name in assigned_menu_names
            if name in menu_ids
        )
        connection.execute(
            sa.text(
                "UPDATE public.roles SET permissions = CAST(:permissions AS jsonb) WHERE id = :id"
            ),
            {"id": role["id"], "permissions": json.dumps(codes)},
        )

    connection.execute(sa.text("DELETE FROM public.role_permissions"))
    for role_id, codes in normalized_roles:
        connection.execute(
            sa.text("""
            INSERT INTO public.role_permissions (id, role_id, permission_id)
            SELECT gen_random_uuid(), :role_id, p.id FROM public.permissions p
            WHERE p.permission_code = ANY(CAST(:codes AS text[]))
              AND p.is_active AND NOT p.is_deleted
        """),
            {"role_id": role_id, "codes": codes},
        )
    connection.execute(
        sa.text("""
        INSERT INTO public.role_menus (id, role_id, menu_id)
        SELECT gen_random_uuid(), r.id, m.id
        FROM public.roles r CROSS JOIN public.menus m
        WHERE upper(r.role_code) IN ('SUPER_ADMIN', 'SUPERADMIN', 'SUPER_ADMINISTRATOR', 'SYSTEM_ADMIN', 'ADMIN')
          AND r.is_active AND NOT r.is_deleted
        ON CONFLICT (role_id, menu_id) DO NOTHING
    """)
    )
    for role_id, menu_id in role_menu_rows:
        connection.execute(
            sa.text("""
            INSERT INTO public.role_menus (id, role_id, menu_id)
            VALUES (gen_random_uuid(), :role_id, :menu_id)
            ON CONFLICT (role_id, menu_id) DO NOTHING
        """),
            {"role_id": role_id, "menu_id": menu_id},
        )


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only to preserve assigned menu and permission records."
    )
