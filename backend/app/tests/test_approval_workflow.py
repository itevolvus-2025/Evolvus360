"""Focused approval-state checks without a live database or email service."""

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import CheckConstraint, create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import get_current_user, get_password_change_user
from app.core.security import verify_password
from app.database.base import Base
from app.models.hrms import (
    Department,
    EmailDispatchOutbox,
    EmployeeBankDetails,
    EmployeeContactDetails,
    EmployeeDocuments,
    EmployeeEmploymentDetails,
    EmployeePersonalDetails,
    Entity,
    Role,
    User,
    UserRole,
)
from app.services import approval_service, auth_service, employee_service


class FakeSession:
    def __init__(self, row):
        self.row = row
        self.added = []
        self.commits = 0

    def scalar(self, _statement):
        return self.row

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass


def _employee():
    user = SimpleNamespace(
        id=uuid4(),
        email="employee@example.test",
        account_status="PENDING_APPROVAL",
        is_active=True,
        password_hash=None,
        must_change_password=False,
        temporary_password_expires_at=None,
        temporary_password_used_at=None,
    )
    return SimpleNamespace(
        id=uuid4(),
        user=user,
        company_email=user.email,
        personal_email=None,
        entity_name="Evolvus 360",
        first_name="Employee",
        last_name="Test",
        profile_status="PENDING_APPROVAL",
        onboarding_status="PENDING_APPROVAL",
        documents=[
            SimpleNamespace(document_type="identity_proof"),
            SimpleNamespace(document_type="cancelled_cheque"),
        ],
        personal_details=object(),
        contact_details=object(),
        bank_details=object(),
        approved_by_user_id=None,
        approved_at=None,
        rejection_reason=None,
        invitation=None,
    )


def test_approval_activates_only_after_decision_and_never_returns_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    employee = _employee()
    session = FakeSession(employee)
    actor = SimpleNamespace(id=uuid4())
    dispatch_row = SimpleNamespace(id=uuid4())
    queued = {}

    def enqueue(*_args, **kwargs):
        queued.update(kwargs["variables"])
        return dispatch_row

    monkeypatch.setattr(approval_service.email_dispatch, "enqueue", enqueue)
    monkeypatch.setattr(approval_service.email_dispatch, "dispatch", lambda _id: False)
    monkeypatch.setattr(approval_service, "assert_employee_or_user_scope", lambda *_args: employee)

    result = approval_service.approve(session, actor, employee.id)

    assert result["onboarding_status"] == "APPROVED"
    assert result["email_dispatch_status"] == "FAILED"
    assert "password" not in result
    assert employee.user.account_status == "ACTIVE"
    assert employee.user.must_change_password is True
    assert employee.user.temporary_password_expires_at > datetime.now(UTC)
    assert employee.user.temporary_password_used_at is None
    assert verify_password(queued["temporary_password"], employee.user.password_hash)
    assert session.commits == 1

    with pytest.raises(HTTPException) as duplicate:
        approval_service.approve(session, actor, employee.id)
    assert duplicate.value.status_code == 409
    assert session.commits == 1


def test_rejection_keeps_account_ineligible_and_requires_reason(monkeypatch) -> None:
    employee = _employee()
    session = FakeSession(employee)
    actor = SimpleNamespace(id=uuid4())
    with pytest.raises(HTTPException) as missing_reason:
        approval_service.reject(session, actor, employee.id, "  ")
    assert missing_reason.value.status_code == 422

    row = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(approval_service.email_dispatch, "enqueue", lambda *a, **k: row)
    monkeypatch.setattr(approval_service.email_dispatch, "dispatch", lambda _id: False)
    monkeypatch.setattr(approval_service, "assert_employee_or_user_scope", lambda *_args: employee)
    result = approval_service.reject(session, actor, employee.id, "Missing proof")
    assert result["onboarding_status"] == "REJECTED"
    assert result["email_dispatch_status"] == "FAILED"
    assert employee.user.account_status == "INVITED"
    assert employee.user.password_hash is None
    assert employee.user.must_change_password is False


def test_submission_approval_and_forced_password_change_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upload_dir = Path.cwd() / "uploads"
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("PII_ENCRYPTION_KEY", key)
    monkeypatch.setenv("JWT_SECRET_KEY", "0123456789abcdef0123456789abcdef")
    monkeypatch.setenv("PRIVATE_UPLOAD_DIR", str(upload_dir))
    get_settings.cache_clear()
    stored_files: list[Path] = []

    def store_document(kind, filename, content_type, contents):
        path = upload_dir / f"approval-test-{uuid4().hex}.pdf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        stored_files.append(path)
        return str(path), filename, content_type

    monkeypatch.setattr(employee_service, "_store_document", store_document)

    bank_table = EmployeeBankDetails.__table__
    regex_check = next(
        check
        for check in bank_table.constraints
        if isinstance(check, CheckConstraint) and "ifsc_code ~" in str(check.sqltext)
    )
    bank_table.constraints.remove(regex_check)
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
    finally:
        bank_table.constraints.add(regex_check)

    session = Session(engine, expire_on_commit=False)
    email_variables = {}
    try:
        from app.core.security import hash_password

        user = User(
            email="employee@example.test",
            first_name="Ari",
            last_name="Employee",
            password_hash=hash_password("OriginalPassword123!"),
            account_status="ACTIVE",
            is_active=True,
        )
        department = Department(name="People", code="PEOPLE", is_active=True)
        entity = Entity(name="Evolvus", code="EV", is_active=True)
        session.add_all([user, department, entity])
        session.flush()
        today = datetime.now(UTC).date()
        employee = EmployeeEmploymentDetails(
            user_id=user.id,
            department_id=department.id,
            entity_id=entity.id,
            employee_code="EV-001",
            first_name="Ari",
            last_name="Employee",
            entity_name=entity.name,
            department_name=department.name,
            designation="Analyst",
            company_email=user.email,
            personal_email="ari@example.test",
            pf_applicable=False,
            joining_date=today,
            employment_start_date=today,
            created_by_user_id=user.id,
            onboarding_status="INVITED",
            profile_status="PENDING",
        )
        session.add(employee)
        session.commit()

        from app.schemas.validators import has_valid_verhoeff

        aadhaar = next(
            str(value)
            for value in range(100_000_000_000, 100_000_001_000)
            if has_valid_verhoeff(str(value))
        )
        submitted = employee_service.submit_employee_onboarding(
            session,
            user,
            {
                "date_of_birth": datetime(1995, 1, 2).date(),
                "gender": "OTHER",
                "mobile_number": "9876543210",
                "aadhaar_number": aadhaar,
                "pan_number": "ABCDE1234F",
                "uan_number": "100912345678",
                "emergency_contact_name": "Contact",
                "emergency_contact_phone": "9812345678",
                "emergency_contact_relationship": "Sibling",
                "bank_name": "Bank",
                "account_number": "1234567890",
                "ifsc_code": "ABCD0123456",
                "qualification": "BSc",
                "skills": "Python",
                "languages": "English",
            },
            {
                "identity_proof": ("id.pdf", "application/pdf", b"%PDF-identity"),
                "cancelled_cheque": ("cheque.pdf", "application/pdf", b"%PDF-cheque"),
            },
        )
        assert submitted["onboarding_status"] == "PENDING_APPROVAL"
        assert user.account_status == "PENDING_APPROVAL"
        session.refresh(employee)
        assert employee.personal_details.aadhaar_number_encrypted == aadhaar
        assert employee.personal_details.pan_number_encrypted == "ABCDE1234F"
        with pytest.raises(HTTPException):
            auth_service.login(session, user.email, "OriginalPassword123!")

        def dispatch(outbox_id):
            row = session.get(EmailDispatchOutbox, outbox_id)
            email_variables.update(
                json.loads(Fernet(key.encode()).decrypt(row.encrypted_payload.encode()))
            )
            return True

        monkeypatch.setattr(approval_service.email_dispatch, "dispatch", dispatch)
        admin = User(
            email="admin@example.test",
            first_name="Admin",
            last_name="User",
            account_status="ACTIVE",
            is_active=True,
        )
        admin_role = Role(
            role_code="SUPER_ADMIN",
            role_name="Super Admin",
            is_active=True,
            is_deleted=False,
        )
        session.add_all([admin, admin_role])
        session.flush()
        session.add(UserRole(user_id=admin.id, role_id=admin_role.id))
        session.commit()
        review_detail = approval_service.details(session, admin, employee.id)
        assert review_detail["personal_details"]["pan_number"] == "ABCDE1234F"
        assert review_detail["personal_details"]["aadhaar_number"] == aadhaar
        approved = approval_service.approve(session, admin, employee.id)
        assert approved["onboarding_status"] == "APPROVED"
        assert "password" not in approved
        temp_password = email_variables["temporary_password"]
        assert verify_password(temp_password, user.password_hash)

        limited = auth_service.login(session, user.email, temp_password)
        assert limited["password_change_required"] is True
        assert limited["refresh_token"] == ""
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=limited["access_token"]
        )
        with pytest.raises(HTTPException):
            get_current_user(credentials, session)
        change_user = get_password_change_user(credentials, session)
        auth_service.change_temporary_password(
            session, change_user, "NewEmployeePassword123!"
        )
        with pytest.raises(HTTPException):
            auth_service.login(session, user.email, temp_password)
        normal = auth_service.login(session, user.email, "NewEmployeePassword123!")
        assert normal["refresh_token"]
        assert user.must_change_password is False
        assert employee.profile_status == "APPROVED"
    finally:
        session.close()
        engine.dispose()
        for file_path in stored_files:
            file_path.unlink(missing_ok=True)
        get_settings.cache_clear()


def test_validate_invitation_does_not_fabricate_company_email():
    employee = SimpleNamespace(
        first_name="Ari",
        last_name="Employee",
        employee_code="EV-001",
        entity_name="Evolvus",
        company_email=None,
        department_name="People",
        pf_applicable=True,
        designation="Engineer",
        profile_status="PENDING",
        onboarding_status="ONBOARDING",
    )
    invitation = SimpleNamespace(
        invitation_status="SENT",
        expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        employee=employee,
    )
    result = employee_service.validate_invitation(FakeSession(invitation), "raw-token")
    assert result["company_email"] is None


def test_approval_hub_company_email_edit_and_approve_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("PII_ENCRYPTION_KEY", key)
    monkeypatch.setenv("JWT_SECRET_KEY", "0123456789abcdef0123456789abcdef")
    get_settings.cache_clear()

    bank_table = EmployeeBankDetails.__table__
    regex_check = next(
        check
        for check in bank_table.constraints
        if isinstance(check, CheckConstraint) and "ifsc_code ~" in str(check.sqltext)
    )
    bank_table.constraints.remove(regex_check)
    engine = create_engine("sqlite://")
    try:
        Base.metadata.create_all(engine)
    finally:
        bank_table.constraints.add(regex_check)

    session = Session(engine, expire_on_commit=False)
    email_variables = {}
    try:
        user = User(
            email="personal@example.test",
            first_name="NoMail",
            last_name="Candidate",
            account_status="PENDING_APPROVAL",
            is_active=False,
        )
        other_user = User(
            email="taken@evolvus.com",
            first_name="Taken",
            last_name="User",
            account_status="ACTIVE",
            is_active=True,
        )
        admin = User(
            email="admin@example.test",
            first_name="Admin",
            last_name="User",
            account_status="ACTIVE",
            is_active=True,
        )
        admin_role = Role(
            role_code="SUPER_ADMIN",
            role_name="Super Admin",
            is_active=True,
            is_deleted=False,
        )
        department = Department(name="People", code="PEOPLE", is_active=True)
        entity = Entity(name="Evolvus", code="EV", is_active=True)
        session.add_all([user, other_user, admin, admin_role, department, entity])
        session.flush()
        session.add(UserRole(user_id=admin.id, role_id=admin_role.id))

        today = datetime.now(UTC).date()
        employee = EmployeeEmploymentDetails(
            user_id=user.id,
            department_id=department.id,
            entity_id=entity.id,
            employee_code="EV-999",
            first_name="NoMail",
            last_name="Candidate",
            entity_name=entity.name,
            department_name=department.name,
            designation="Engineer",
            company_email=None,
            personal_email="personal@example.test",
            pf_applicable=True,
            joining_date=today,
            employment_start_date=today,
            created_by_user_id=admin.id,
            onboarding_status="PENDING_APPROVAL",
            profile_status="PENDING",
            employment_status="ACTIVE",
        )
        session.add(employee)
        session.flush()
        session.add_all(
            [
                EmployeePersonalDetails(
                    employee_id=employee.id,
                    birth_date=datetime(1996, 5, 10, tzinfo=UTC).date(),
                    gender="FEMALE",
                    aadhaar_number_encrypted="123456789012",
                    aadhaar_number_last_four="9012",
                    pan_number_encrypted="ABCDE1234F",
                ),
                EmployeeContactDetails(
                    employee_id=employee.id,
                    mobile_number="9876543210",
                    emergency_contact_name="Contact",
                    emergency_contact_phone="9812345678",
                    emergency_contact_relation="Sibling",
                ),
                EmployeeBankDetails(
                    employee_id=employee.id,
                    bank_name="Bank",
                    bank_account_number_encrypted="1234567890",
                    bank_account_number_last_four="7890",
                    ifsc_code="ABCD0123456",
                ),
                EmployeeDocuments(
                    employee_id=employee.id,
                    document_type="identity_proof",
                    storage_path="/tmp/id.pdf",
                    original_filename="id.pdf",
                    mime_type="application/pdf",
                    file_size_bytes=10,
                ),
                EmployeeDocuments(
                    employee_id=employee.id,
                    document_type="cancelled_cheque",
                    storage_path="/tmp/cheque.pdf",
                    original_filename="cheque.pdf",
                    mime_type="application/pdf",
                    file_size_bytes=10,
                ),
            ]
        )
        session.commit()

        # Without company email, approval must fail
        with pytest.raises(HTTPException) as missing_exc:
            approval_service.approve(session, admin, employee.id)
        assert missing_exc.value.status_code == 409

        # Duplicate company email must be rejected
        with pytest.raises(HTTPException) as dup_exc:
            approval_service.update_company_email(
                session, admin, employee.id, "taken@evolvus.com"
            )
        assert dup_exc.value.status_code == 409

        # Saving company email persists in DB on both employee and user
        updated = approval_service.update_company_email(
            session, admin, employee.id, "  Candidate.Work@Evolvus.com  "
        )
        assert updated["company_email"] == "candidate.work@evolvus.com"
        session.refresh(employee)
        session.refresh(user)
        assert employee.company_email == "candidate.work@evolvus.com"
        assert user.email == "candidate.work@evolvus.com"

        def dispatch(outbox_id):
            row = session.get(EmailDispatchOutbox, outbox_id)
            email_variables.update(
                json.loads(Fernet(key.encode()).decrypt(row.encrypted_payload.encode()))
            )
            return True

        monkeypatch.setattr(approval_service.email_dispatch, "dispatch", dispatch)

        # Approving can also finalize an updated company email in the same step
        approved = approval_service.approve(
            session, admin, employee.id, company_email="candidate.final@evolvus.com"
        )
        assert approved["onboarding_status"] == "APPROVED"
        assert approved["email_dispatch_status"] == "DISPATCHED"
        session.refresh(employee)
        session.refresh(user)
        assert employee.company_email == "candidate.final@evolvus.com"
        assert user.email == "candidate.final@evolvus.com"
        assert email_variables["employee_email"] == "candidate.final@evolvus.com"

        # Editing company email via Approval Hub is blocked after approval
        with pytest.raises(HTTPException) as post_exc:
            approval_service.update_company_email(
                session, admin, employee.id, "another@evolvus.com"
            )
        assert post_exc.value.status_code == 409
    finally:
        session.close()
        engine.dispose()
        get_settings.cache_clear()
