"""Create or update a global Super Admin with full access to all system modules."""

import argparse
import getpass
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.exc import DBAPIError
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import normalize_email, validate_password_strength
from app.database.seed import run_seed
from app.database.session import SessionLocal
from app.models.hrms import Menu, Permission, Role, RoleMenu, UserRole
from app.services.auth_service import create_super_admin
from app.services.authorization_service import effective_permission_codes


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create or configure a Super Admin user with access to all modules."
    )
    parser.add_argument("--email", help="Super Admin email address", default=None)
    parser.add_argument("--password", help="Super Admin password (min 8 chars with upper, lower, number, symbol)", default=None)
    parser.add_argument("--first-name", help="First name", default=None)
    parser.add_argument("--last-name", help="Last name", default=None)

    args = parser.parse_args()

    # If flags are provided via CLI, use them; otherwise, prompt interactively
    if args.email:
        raw_email = args.email
    else:
        raw_email = input("Email: ").strip()

    try:
        email = normalize_email(TypeAdapter(EmailStr).validate_python(raw_email))
    except ValidationError:
        print("A valid email address is required.", file=sys.stderr)
        return 1

    first_name = (args.first_name or "").strip()
    if not first_name:
        first_name = input("First name: ").strip()

    last_name = (args.last_name or "").strip()
    if not last_name:
        last_name = input("Last name: ").strip()

    if not first_name or not last_name:
        print("First name and last name are required.", file=sys.stderr)
        return 1

    if args.password:
        password = args.password
    else:
        password = getpass.getpass("Password: ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Passwords do not match.", file=sys.stderr)
            return 1

    try:
        validate_password_strength(password)
    except ValueError as exc:
        print(f"Password requirement error: {exc}", file=sys.stderr)
        return 1

    db = None
    try:
        database_url = get_settings().database_url
        if not database_url:
            raise RuntimeError("DATABASE_URL is missing from the backend configuration.")
        seed_summary = run_seed(database_url)
        print(
            "Access catalog ready: "
            f"{seed_summary['menus']} menu rows and "
            f"{seed_summary['permissions']} permission rows processed."
        )

        db = SessionLocal()
        user = create_super_admin(db, email, first_name, last_name, password)
        role = db.scalar(
            select(Role).join(UserRole, UserRole.role_id == Role.id).where(
                UserRole.user_id == user.id,
                Role.role_code == "SUPER_ADMIN",
                Role.is_deleted.is_(False),
            )
        )
        if role is None:
            raise LookupError("Super Admin role assignment was not persisted.")
        granted_menu_count = db.scalar(
            select(func.count()).select_from(RoleMenu).where(RoleMenu.role_id == role.id)
        ) or 0
        available_menu_count = db.scalar(select(func.count()).select_from(Menu)) or 0
        granted_permission_count = len(effective_permission_codes(db, user.id))
        available_permission_count = db.scalar(
            select(func.count()).select_from(Permission).where(
                Permission.is_active.is_(True), Permission.is_deleted.is_(False)
            )
        ) or 0
        if (
            granted_menu_count != available_menu_count
            or granted_permission_count != available_permission_count
        ):
            raise RuntimeError(
                "Super Admin access verification failed: "
                f"menus {granted_menu_count}/{available_menu_count}, "
                f"active permissions {granted_permission_count}/{available_permission_count}. "
                "Rerun this command after resolving the access catalog issue."
            )
        print("\n=======================================================")
        print(f" SUCCESS: Super Admin user configured successfully!")
        print("=======================================================")
        print(f" User ID    : {user.id}")
        print(f" Email      : {user.email}")
        print(f" Name       : {user.first_name} {user.last_name}")
        print(f" Role       : SUPER_ADMIN (Super Admin)")
        print(f" Status     : {user.account_status}")
        print(
            " Menus Granted: "
            f"{granted_menu_count}/{available_menu_count}"
        )
        print(
            " Active Permissions Granted: "
            f"{granted_permission_count}/{available_permission_count}"
        )
        print(" Granted Permissions:")
        for perm in sorted(effective_permission_codes(db, user.id)):
            print(f"   [✓] {perm}")
        print("=======================================================\n")
        return 0
    except (ValueError, LookupError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except DBAPIError as exc:
        detail = str(getattr(exc, "orig", exc)).strip()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None)
        if sqlstate:
            print(
                f"Super Admin creation failed ({type(exc).__name__}, "
                f"SQLSTATE {sqlstate}): {detail}",
                file=sys.stderr,
            )
        else:
            print(
                f"Super Admin creation failed ({type(exc).__name__}): {detail}",
                file=sys.stderr,
            )
        return 1
    except Exception as exc:
        print(f"Super Admin creation failed ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    finally:
        password = ""
        if db is not None:
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
