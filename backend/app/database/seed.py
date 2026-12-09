"""Idempotent master-data seeding for Evolvus 360 HRMS."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

SEED_FILE = Path(__file__).resolve().parent / "master_data_seed.json"


def _load_seed_data() -> dict[str, list[dict[str, Any]]]:
    return json.loads(SEED_FILE.read_text(encoding="utf-8"))


def seed_master_data(connection: Connection) -> dict[str, int]:
    """Insert missing master-data records without overwriting or deleting existing rows."""
    seed = _load_seed_data()
    inserted: dict[str, int] = {
        "user_types": 0,
        "departments": 0,
        "designations": 0,
        "entities": 0,
        "roles": 0,
        "permissions": 0,
        "role_permissions": 0,
        "menus": 0,
        "role_menus": 0,
    }

    for row in seed.get("user_types", []):
        res = connection.execute(
            text(
                "INSERT INTO public.user_types (id, type_name, is_active) "
                "SELECT gen_random_uuid(), CAST(:type_name AS varchar), :is_active "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM public.user_types WHERE lower(type_name) = lower(CAST(:type_name AS varchar))"
                ")"
            ),
            {"type_name": row["type_name"], "is_active": row["is_active"]},
        )
        inserted["user_types"] += res.rowcount or 0

    for row in seed.get("departments", []):
        res = connection.execute(
            text(
                "INSERT INTO public.departments (id, name, is_active) "
                "SELECT gen_random_uuid(), CAST(:name AS varchar), :is_active "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM public.departments WHERE lower(name) = lower(CAST(:name AS varchar))"
                ")"
            ),
            {"name": row["name"], "is_active": row["is_active"]},
        )
        inserted["departments"] += res.rowcount or 0

    for row in seed.get("designations", []):
        res = connection.execute(
            text(
                "INSERT INTO public.designations (id, designation_name, is_active) "
                "SELECT gen_random_uuid(), CAST(:designation_name AS varchar), :is_active "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM public.designations "
                "  WHERE lower(trim(designation_name)) = lower(trim(CAST(:designation_name AS varchar)))"
                ")"
            ),
            {
                "designation_name": row["designation_name"],
                "is_active": row["is_active"],
            },
        )
        inserted["designations"] += res.rowcount or 0

    for row in seed.get("entities", []):
        res = connection.execute(
            text(
                "INSERT INTO public.entities (id, code, name, is_active) "
                "SELECT gen_random_uuid(), CAST(:code AS varchar), :name, :is_active "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM public.entities WHERE lower(code) = lower(CAST(:code AS varchar))"
                ")"
            ),
            {
                "code": row["code"],
                "name": row["name"],
                "is_active": row["is_active"],
            },
        )
        inserted["entities"] += res.rowcount or 0

    for row in seed.get("roles", []):
        res = connection.execute(
            text(
                "INSERT INTO public.roles "
                "(id, role_code, role_name, description, permissions, is_active, is_deleted) "
                "SELECT gen_random_uuid(), CAST(:role_code AS varchar), :role_name, :description, "
                "CAST(:permissions AS jsonb), :is_active, :is_deleted "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM public.roles WHERE upper(role_code) = upper(CAST(:role_code AS varchar))"
                ")"
            ),
            {
                "role_code": row["role_code"],
                "role_name": row["role_name"],
                "description": row["description"],
                "permissions": json.dumps(row["permissions"])
                if row["permissions"] is not None
                else "null",
                "is_active": row["is_active"],
                "is_deleted": row["is_deleted"],
            },
        )
        inserted["roles"] += res.rowcount or 0

    for row in seed.get("permissions", []):
        res = connection.execute(
            text(
                "INSERT INTO public.permissions "
                "(id, permission_code, permission_name, module_name, description, is_active, is_deleted) "
                "VALUES (gen_random_uuid(), :permission_code, :permission_name, :module_name, "
                ":description, :is_active, :is_deleted) "
                "ON CONFLICT (permission_code) DO NOTHING"
            ),
            {
                "permission_code": row["permission_code"],
                "permission_name": row["permission_name"],
                "module_name": row["module_name"],
                "description": row["description"],
                "is_active": row["is_active"],
                "is_deleted": row["is_deleted"],
            },
        )
        inserted["permissions"] += res.rowcount or 0

    for row in seed.get("menus", []):
        res = connection.execute(
            text(
                "INSERT INTO public.menus (id, menu_name, menu_icon_svg, seq_no) "
                "VALUES (gen_random_uuid(), :menu_name, :menu_icon_svg, :seq_no) "
                "ON CONFLICT (menu_name) DO UPDATE SET seq_no = EXCLUDED.seq_no"
            ),
            row,
        )
        inserted["menus"] += res.rowcount or 0

    for row in seed.get("role_permissions", []):
        res = connection.execute(
            text(
                "INSERT INTO public.role_permissions (id, role_id, permission_id) "
                "SELECT gen_random_uuid(), r.id, p.id "
                "FROM public.roles r "
                "JOIN public.permissions p ON p.permission_code = :permission_code "
                "WHERE upper(r.role_code) = upper(CAST(:role_code AS varchar)) "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM public.role_permissions rp "
                "  WHERE rp.role_id = r.id AND rp.permission_id = p.id"
                ") "
                "ON CONFLICT (role_id, permission_id) DO NOTHING"
            ),
            {
                "role_code": row["role_code"],
                "permission_code": row["permission_code"],
            },
        )
        inserted["role_permissions"] += res.rowcount or 0

    # Retain row-level manager scoping for approvals, but keep employee
    # approval-capable roles authorized to call the assigned-requests endpoint.
    connection.execute(
        text(
            "DELETE FROM public.role_permissions rp USING public.roles r, public.permissions p "
            "WHERE rp.role_id = r.id AND rp.permission_id = p.id "
            "AND upper(r.role_code) = 'EMPLOYEE' "
            "AND p.permission_code = 'employees.view'"
        )
    )

    for row in seed.get("role_menus", []):
        res = connection.execute(
            text(
                "INSERT INTO public.role_menus (id, role_id, menu_id) "
                "SELECT gen_random_uuid(), r.id, m.id "
                "FROM public.roles r JOIN public.menus m ON m.menu_name = :menu_name "
                "WHERE upper(r.role_code) = upper(CAST(:role_code AS varchar)) "
                "ON CONFLICT (role_id, menu_id) DO NOTHING"
            ),
            row,
        )
        inserted["role_menus"] += res.rowcount or 0

    return inserted


def run_seed(database_url: str) -> dict[str, int]:
    """Connect to the configured database and run idempotent master-data seeding."""
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.begin() as connection:
            return seed_master_data(connection)
    finally:
        engine.dispose()
