from pathlib import Path

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import (
    ForeignKey,
    Integer,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    create_engine,
    inspect,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from alembic import command
from app.core.config import get_settings
from app.database.base import NAMING_CONVENTION, Base
from app.models.mixins import SoftDeleteMixin, TimestampMixin

BACKEND_DIR = Path(__file__).resolve().parents[2]


def alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


def test_base_metadata_registers_models_with_constraint_names() -> None:
    class MetadataParent(Base):
        __tablename__ = "migration_metadata_parent"

        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    class MetadataProbe(Base):
        __tablename__ = "migration_metadata_probe"

        id: Mapped[int] = mapped_column(Integer, primary_key=True)
        slug: Mapped[str] = mapped_column(String(40), unique=True)
        parent_id: Mapped[int] = mapped_column(
            ForeignKey("migration_metadata_parent.id"), index=True
        )

    class TimestampProbe(Base, TimestampMixin, SoftDeleteMixin):
        __tablename__ = "migration_timestamp_probe"

        id: Mapped[int] = mapped_column(Integer, primary_key=True)

    try:
        assert Base.metadata.naming_convention == NAMING_CONVENTION
        assert "migration_metadata_probe" in Base.metadata.tables
        table = Base.metadata.tables["migration_metadata_probe"]
        unique = next(
            constraint
            for constraint in table.constraints
            if isinstance(constraint, UniqueConstraint)
        )
        primary_key = next(
            constraint
            for constraint in table.constraints
            if isinstance(constraint, PrimaryKeyConstraint)
        )
        assert unique.name == "uq_migration_metadata_probe_slug"
        assert primary_key.name == "pk_migration_metadata_probe"
        foreign_key = next(iter(table.foreign_key_constraints))
        index = next(iter(table.indexes))
        assert foreign_key.name == (
            "fk_migration_metadata_probe_parent_id_migration_metadata_parent"
        )
        assert index.name == "ix_migration_metadata_probe_parent_id"
        timestamp_table = Base.metadata.tables["migration_timestamp_probe"]
        assert timestamp_table.c.created_at.type.timezone is True
        assert timestamp_table.c.updated_at.type.timezone is True
        assert timestamp_table.c.deleted_at.nullable is True
    finally:
        Base.metadata.remove(TimestampProbe.__table__)
        Base.metadata.remove(MetadataProbe.__table__)
        Base.metadata.remove(MetadataParent.__table__)


def test_alembic_config_points_to_migration_directory_without_credentials() -> None:
    config = alembic_config()

    assert (
        Path(config.get_main_option("script_location")).resolve()
        == (BACKEND_DIR / "alembic").resolve()
    )
    assert config.get_main_option("sqlalchemy.url") == ""


def test_alembic_loads_database_url_from_application_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql+psycopg://migration-host/evolvus360"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    try:
        assert get_settings().database_url == url
    finally:
        get_settings.cache_clear()


def test_alembic_offline_upgrade_uses_environment_database_url(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://migration-host/evolvus360")
    get_settings.cache_clear()
    try:
        command.upgrade(alembic_config(), "head", sql=True)
    finally:
        get_settings.cache_clear()

    sql_output = capsys.readouterr().out
    assert "CREATE TABLE alembic_version" in sql_output
    assert "0001_initial_baseline" in sql_output
    assert "INSERT INTO public.permissions" in sql_output
    assert "Cannot normalize designations with case/whitespace collisions" in sql_output
    assert "employees.manage.global" in sql_output
    assert "ADD COLUMN IF NOT EXISTS cl_eligibility_months" in sql_output
    assert "ADD COLUMN IF NOT EXISTS sl_annual_entitlement" in sql_output
    assert "CREATE TABLE notices" in sql_output
    assert "CREATE TABLE notice_recipients" in sql_output
    assert "CREATE TABLE notice_attachments" in sql_output
    assert "CREATE TABLE notice_email_logs" in sql_output
    assert "'notices.view'" in sql_output
    assert "'notices.manage'" in sql_output
    assert "'notices.project.manage'" in sql_output
    assert "'Notice Board'" in sql_output
    assert "jsonb_typeof(r.permissions) = 'array'" in sql_output


def test_migration_discovery_finds_hrms_head_and_preserves_baseline() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())

    assert len(scripts.get_heads()) == 1
    revision = scripts.get_revision(scripts.get_heads()[0])
    assert revision is not None
    assert revision.revision == scripts.get_heads()[0]
    assert revision.revision == "a9b8c7d6e5f4"
    assert revision.down_revision == "f7a8b9c0d1e2"
    assert scripts.get_revision("f7a8b9c0d1e2").down_revision == "d3e4f5a6b7c8"
    assert scripts.get_revision("d3e4f5a6b7c8").down_revision == "c2d3e4f5a6b7"
    assert scripts.get_revision("7b3f04ce89a1").down_revision == "5d24a1e09c13"
    assert scripts.get_revision("5d24a1e09c13").down_revision == "9a6c2f81d4b0"
    assert scripts.get_revision("9a6c2f81d4b0").down_revision == "fbc93a10e662"
    assert scripts.get_revision("0001_initial_baseline").down_revision is None
    assert scripts.get_revision("b8f3c14e6a29").down_revision == "a7d9c2e84b16"
    assert scripts.get_revision("a1b2c3d4e5f6").down_revision == "fbc93a10e662"
    deployment_script = (BACKEND_DIR.parent / "db-migrate").read_text(
        encoding="utf-8"
    )
    assert '"a9b8c7d6e5f4"' in deployment_script
    assert "current_heads != set(heads)" in deployment_script
    assert '".venv" / "bin" / "python"' in deployment_script
    notice_rev = Path(scripts.get_revision("f7a8b9c0d1e2").module.__file__).read_text(encoding="utf-8")
    assert "_missing_table" in notice_rev
    assert "jsonb_typeof(r.permissions) = 'array'" in notice_rev
    pm_rev = Path(scripts.get_revision("a9b8c7d6e5f4").module.__file__).read_text(encoding="utf-8")
    assert "jsonb_typeof(r.permissions) = 'array'" in pm_rev


def test_leave_policy_accrual_columns_repair_existing_rows_idempotently() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revisions = [
        scripts.get_revision(revision).module
        for revision in (
            "b7c2e4f6a810",
            "c2d3e4f5a6b7",
            "d3e4f5a6b7c8",
        )
    ]
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE leave_policies ("
                    "id INTEGER PRIMARY KEY, "
                    "cl_annual_entitlement NUMERIC(7, 2) NOT NULL)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO leave_policies (id, cl_annual_entitlement) "
                    "VALUES (1, 8)"
                )
            )
            with Operations.context(MigrationContext.configure(connection)):
                for migration in revisions:
                    migration.upgrade()
                # A pre-existing column or a repeated deploy must not trigger
                # duplicate-column errors.
                for migration in revisions:
                    migration.upgrade()

            columns = {
                column["name"]
                for column in inspect(connection).get_columns("leave_policies")
            }
            assert {
                "cl_annual_entitlement",
                "cl_eligibility_months",
                "sl_annual_entitlement",
            } <= columns
            row = connection.execute(
                text(
                    "SELECT cl_annual_entitlement, cl_eligibility_months, "
                    "sl_annual_entitlement FROM leave_policies WHERE id = 1"
                )
            ).one()
            assert tuple(row) == (8, 3, 0)
    finally:
        engine.dispose()


def test_leave_migration_follows_attendance_log_and_has_reversible_changes() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    leave = scripts.get_revision("d8e9f0a1b2c3")
    assert leave is not None and leave.down_revision == "d1e2f3a4b5c6"
    accrual_columns = scripts.get_revision("d3e4f5a6b7c8")
    assert accrual_columns is not None
    assert accrual_columns.down_revision == "c2d3e4f5a6b7"
    assert callable(accrual_columns.module.upgrade)
    assert callable(accrual_columns.module.downgrade)
    final = scripts.get_revision("e1f2a3b4c5d6")
    assert final is not None and callable(final.module.upgrade) and callable(final.module.downgrade)
    source = Path(final.module.__file__).read_text(encoding="utf-8")
    assert "upper(r.role_code) IN ('SUPER_ADMIN','SUPERADMIN','SUPER_ADMINISTRATOR','SYSTEM_ADMIN','ADMIN')" in source
    assert "lower(m.menu_name) = 'leave management'" in source
    assert "p.permission_code IN ('leave.admin.view','leave.policy.manage')" in source


def test_approved_leave_backfill_casts_policy_json_and_uses_weekly_off_setting() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revision = scripts.get_revision("d9e0f1a2b3c4")
    assert revision is not None
    source = Path(revision.module.__file__).read_text(encoding="utf-8")
    assert "COALESCE((lp.settings->'weekly_off_days')::jsonb" in source
    assert "'[\"SUNDAY\"]'::jsonb" in source


def test_session_permission_migration_supports_offline_mode() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    migration = Path(scripts.get_revision("a1b2c3d4e5f6").module.__file__).read_text(encoding="utf-8")
    assert "op.get_context().as_sql" in migration
    assert "fetchall()" in migration  # retained for online row-wise behavior
    assert "UPDATE public.roles" in migration


def test_relational_restore_migrates_legacy_master_rows_before_drop() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revision = scripts.get_revision("c4a17e63d29b")
    assert revision is not None
    source = Path(revision.module.__file__).read_text(encoding="utf-8")

    assert "master_data is expected to remain absent" not in source
    assert "WHERE group_type = 'mst-roles'" in source
    assert "WHERE group_type = 'mst-permissions'" in source
    assert "WHERE group_type = 'mst-menus'" in source
    assert "is_deleted, created_at, updated_at" in source
    assert "Cannot safely restore departments/entities" in source
    assert "EXECUTE 'DROP TABLE public.master_data'" in source


def test_application_has_no_master_data_table_dependency() -> None:
    app_dir = BACKEND_DIR / "app"
    source_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in app_dir.rglob("*.py")
        if "__pycache__" not in path.parts and "tests" not in path.parts
    )

    assert "public.master_data" not in source_text
    assert "FROM master_data" not in source_text
    assert "JOIN master_data" not in source_text


def test_company_registry_removal_is_forward_only_and_preserves_scope_columns() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revision = scripts.get_revision("b8f3c14e6a29")
    assert revision is not None
    source = Path(revision.module.__file__).read_text(encoding="utf-8")

    assert "DROP TABLE public.companies" in source
    assert "con.confrelid = 'public.companies'::regclass" in source
    assert "DROP CASCADE" not in source
    assert "company_id" in source
    assert "is forward-only" in source


def test_entity_legacy_columns_are_removed_by_forward_migration() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revision = scripts.get_revision("c5a8d143e67b")
    assert revision is not None
    source = Path(revision.module.__file__).read_text(encoding="utf-8")

    assert "DROP COLUMN IF EXISTS company_id" in source
    assert "DROP COLUMN IF EXISTS next_employee_sequence" in source
    assert "DROP TABLE" not in source
    assert "is forward-only" in source


def test_password_reset_revision_has_reversible_migration_functions() -> None:
    scripts = ScriptDirectory.from_config(alembic_config())
    revision = scripts.get_revision("b8e683b32e35")
    assert revision is not None
    assert callable(revision.module.upgrade)
    assert callable(revision.module.downgrade)
    source = revision.module.__file__
    assert source is not None
    migration = Path(source).read_text(encoding="utf-8")
    assert "op.create_table(" in migration
    assert '"password_reset_tokens"' in migration
    assert 'op.drop_table("password_reset_tokens"' in migration


def test_application_does_not_run_migrations_automatically() -> None:
    main_source = (BACKEND_DIR / "app" / "main.py").read_text(encoding="utf-8")

    assert "alembic" not in main_source.lower()
    assert "upgrade(" not in main_source
