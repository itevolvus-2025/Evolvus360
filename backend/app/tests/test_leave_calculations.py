from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4

from app.services.leave_service import (
    _months_later,
    approval_chain,
    approval_transition,
    balance_payload,
    decide,
    request_cancellation,
    entitlement,
    leave_days_for_range,
    required_advance_notice_days,
    working_days_between,
)


def test_eleven_month_eligibility_includes_probationary_service() -> None:
    assert _months_later(date(2026, 1, 31), 11) == date(2026, 12, 31)
    assert _months_later(date(2026, 3, 31), 11) == date(2027, 2, 28)


def test_cl_entitlement_is_pro_rated_by_remaining_financial_year_days() -> None:
    employee = SimpleNamespace(joining_date=date(2026, 10, 1))
    policy = SimpleNamespace(
        financial_year_start=date(2026, 4, 1),
        financial_year_end=date(2027, 3, 31),
        cl_annual_entitlement=Decimal("8"),
        pl_eligibility_months=11,
    )
    result = entitlement(None, employee, policy, "CL")
    assert result == Decimal("3.5")


def test_pl_is_never_fixed_credited_by_initial_entitlement() -> None:
    employee = SimpleNamespace(
        joining_date=date(2025, 1, 1), employment_start_date=date(2025, 1, 1)
    )
    policy = SimpleNamespace(
        financial_year_start=date(2026, 4, 1),
        financial_year_end=date(2027, 3, 31),
        cl_annual_entitlement=Decimal("8"),
        pl_eligibility_months=11,
    )
    assert entitlement(None, employee, policy, "PL") == Decimal("0")


def test_approval_chain_handles_both_single_and_missing_managers() -> None:
    project_manager, reporting_manager = uuid4(), uuid4()
    assert approval_chain(project_manager, reporting_manager) == [
        (1, project_manager),
        (2, reporting_manager),
    ]
    assert approval_chain(project_manager, None) == [(1, project_manager)]
    assert approval_chain(None, reporting_manager) == [(1, reporting_manager)]
    assert approval_chain(None, None) == []
    assert approval_chain(project_manager, project_manager) == [(1, project_manager)]


def test_both_managers_approve_in_sequence_and_rejection_stops_flow() -> None:
    pm, manager = uuid4(), uuid4()
    assert approval_transition(
        current_level=1,
        project_manager_id=pm,
        reporting_manager_id=manager,
        decision="APPROVE",
    ) == (2, "PENDING")
    assert approval_transition(
        current_level=2,
        project_manager_id=pm,
        reporting_manager_id=manager,
        decision="APPROVE",
    ) == (2, "APPROVED")
    assert approval_transition(
        current_level=1,
        project_manager_id=pm,
        reporting_manager_id=manager,
        decision="REJECT",
    ) == (1, "REJECTED")


def test_single_reporting_manager_and_cancellation_transitions() -> None:
    manager = uuid4()
    assert approval_transition(
        current_level=1,
        project_manager_id=None,
        reporting_manager_id=manager,
        decision="APPROVE",
    ) == (1, "APPROVED")
    assert approval_transition(current_level=1, project_manager_id=uuid4(), reporting_manager_id=manager, decision="APPROVE", is_cancellation=True) == (2, "CANCEL_PENDING")
    assert approval_transition(current_level=2, project_manager_id=uuid4(), reporting_manager_id=manager, decision="APPROVE", is_cancellation=True) == (2, "CANCELLED")
    assert approval_transition(current_level=1, project_manager_id=uuid4(), reporting_manager_id=manager, decision="REJECT", is_cancellation=True) == (1, "APPROVED")


def test_long_leave_uses_management_approval_after_manager_chain() -> None:
    pm, manager = uuid4(), uuid4()
    assert approval_transition(current_level=1, project_manager_id=pm, reporting_manager_id=manager, decision="APPROVE", requires_management_approval=True) == (2, "PENDING")
    assert approval_transition(current_level=2, project_manager_id=pm, reporting_manager_id=manager, decision="APPROVE", requires_management_approval=True) == (0, "PENDING")
    assert approval_transition(current_level=0, project_manager_id=pm, reporting_manager_id=manager, decision="APPROVE", requires_management_approval=True) == (0, "APPROVED")


def test_post_facto_deadline_counts_workdays() -> None:
    assert working_days_between(date(2026, 12, 4), date(2026, 12, 8)) == 4


def test_leave_duration_uses_configured_weekly_off_days() -> None:
    # Sunday is the default weekly off. Saturday remains a working day.
    friday = date(2026, 12, 11)
    monday = date(2026, 12, 14)
    assert leave_days_for_range(friday, monday) == Decimal("3")
    assert leave_days_for_range(friday, monday, weekly_off_days={5, 6}) == Decimal("2")
    assert leave_days_for_range(date(2026, 12, 13), date(2026, 12, 16)) == Decimal("3")
    assert leave_days_for_range(date(2026, 12, 13), date(2026, 12, 13)) == Decimal("0")
    assert leave_days_for_range(date(2026, 12, 13), date(2026, 12, 13), half_day=True) == Decimal("0")


def test_fixed_advance_notice_rules_by_leave_duration() -> None:
    assert required_advance_notice_days("CL", Decimal("1")) == 3
    assert required_advance_notice_days("PL", Decimal("1")) == 3
    assert required_advance_notice_days("CL", Decimal("2")) == 6
    assert required_advance_notice_days("PL", Decimal("4")) == 6
    assert required_advance_notice_days("SL", Decimal("1")) == 0
    assert required_advance_notice_days("CL", Decimal("0.5")) == 0


import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.leave import LeaveRequestRecord
from app.services import leave_service
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.models.hrms import EmployeeEmploymentDetails, User
from app.models.attendance import DailyAttendance
from app.models.leave import (
    EmployeeLeaveBalance,
    LeaveApprovalHistory,
    LeavePolicy,
    LeaveRequestRecord,
    LeaveTransaction,
)


def _leave_db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    # Create only tables exercised here. The full HRMS metadata contains
    # PostgreSQL-only regex checks that SQLite cannot compile.
    tables = [
        "users",
        "employee_employment_details",
        "leave_policies",
        "employee_leave_balances",
        "leave_requests",
        "leave_approval_history",
        "leave_transactions",
        "leave_balance_adjustments",
        "daily_attendance",
        "projects",
        "project_members",
        "project_managers",
    ]
    with engine.begin() as connection:
        for table in tables:
            Base.metadata.tables[table].create(connection)
    return engine


def _fixture(db: Session):
    applicant_user = User(email="applicant@example.test", first_name="A", last_name="T", account_status="ACTIVE")
    manager_user = User(email="manager@example.test", first_name="G", last_name="M", account_status="ACTIVE")
    db.add_all([applicant_user, manager_user])
    db.flush()
    applicant = EmployeeEmploymentDetails(
        user_id=applicant_user.id, employee_code="E-1", first_name="Atharva", last_name="T",
        department_name="Engineering", designation="Developer", personal_email="a@example.test",
        joining_date=date.today() - timedelta(days=300), employment_start_date=date.today() - timedelta(days=300),
        created_by_user_id=manager_user.id, reporting_manager_employee_id=None,
    )
    manager = EmployeeEmploymentDetails(
        user_id=manager_user.id, employee_code="E-2", first_name="Ganesh", last_name="M",
        department_name="Engineering", designation="Manager", personal_email="g@example.test",
        joining_date=date.today() - timedelta(days=900), employment_start_date=date.today() - timedelta(days=900),
        created_by_user_id=manager_user.id,
    )
    db.add_all([applicant, manager])
    db.flush()
    applicant.reporting_manager_employee_id = manager.id
    policy = LeavePolicy(
        financial_year_start=date(date.today().year, 1, 1),
        financial_year_end=date(date.today().year, 12, 31), effective_date=date(date.today().year, 1, 1),
        active=True, leave_types=["CL", "PL"], cl_annual_entitlement=Decimal("8"),
        settings={},
    )
    db.add(policy)
    db.flush()
    balance = EmployeeLeaveBalance(
        employee_id=applicant.id, policy_id=policy.id, leave_type="CL",
        entitlement=Decimal("8"), consumed=Decimal("0"), pending=Decimal("0"), adjustments=Decimal("0"),
    )
    db.add(balance)
    db.flush()
    request = LeaveRequestRecord(
        employee_id=applicant.id, policy_id=policy.id, leave_type="CL",
        from_date=date.today() + timedelta(days=20), to_date=date.today() + timedelta(days=20),
        days=Decimal("1.5"), half_day=False, reason="Family event", status="PENDING",
        current_approval_level=1, total_approval_levels=1, reporting_manager_employee_id=manager.id,
    )
    db.add(request)
    db.commit()
    return applicant_user, manager_user, applicant, manager, policy, balance, request

def test_leave_approval_consumes_balance_once_and_replay_is_rejected():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, manager_user, _, _, _, balance, request = _fixture(db)
            result = decide(db, manager_user, request.id, "APPROVE", None)
            assert result["status"] == "APPROVED"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == Decimal("1.50")
            attendance = db.scalar(
                select(DailyAttendance).where(
                    DailyAttendance.employee_id == request.employee_id,
                    DailyAttendance.work_date == request.from_date,
                )
            )
            assert attendance is not None
            assert attendance.status == "on_leave"
            assert attendance.remarks == "Approved CL leave"
            assert db.scalar(select(LeaveTransaction).where(LeaveTransaction.request_id == request.id)).transaction_type == "DEBIT"
            with pytest.raises(HTTPException) as replay:
                decide(db, manager_user, request.id, "APPROVE", None)
            assert replay.value.status_code == 409
            assert len(db.scalars(select(LeaveTransaction).where(LeaveTransaction.request_id == request.id)).all()) == 1
    finally:
        engine.dispose()


def test_half_day_approval_marks_attendance_and_weekend_days_are_skipped():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, manager_user, applicant, _, _, _, request = _fixture(db)
            # A half-day application is for one scheduled working date only.
            friday = date.today() + timedelta(days=20)
            while friday.weekday() != 4:
                friday += timedelta(days=1)
            monday = friday
            request.from_date = friday
            request.to_date = monday
            request.days = Decimal("1")
            request.half_day = True
            db.commit()

            result = decide(db, manager_user, request.id, "APPROVE", None)
            assert result["status"] == "APPROVED"
            rows = db.scalars(
                select(DailyAttendance)
                .where(
                    DailyAttendance.employee_id == applicant.id,
                    DailyAttendance.work_date.between(friday, monday),
                )
                .order_by(DailyAttendance.work_date)
            ).all()
            assert [(row.work_date, row.status, row.worked_minutes) for row in rows] == [
                (friday, "on_leave", 240),
            ]
    finally:
        engine.dispose()


def test_sunday_inside_leave_range_counts_three_days_and_is_not_marked_as_leave():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, manager_user, applicant, _, _, balance, _ = _fixture(db)
            # Friday through Monday is four calendar dates; Sunday is the
            # configured weekly off, leaving Friday, Saturday and Monday.
            friday = date.today() + timedelta(days=20)
            while friday.weekday() != 4:
                friday += timedelta(days=1)
            tuesday = friday + timedelta(days=4)
            monday = friday + timedelta(days=3)
            request_data = {
                "leave_type": "CL",
                "from_date": friday,
                "to_date": monday,
                "days": Decimal("3"),
                "half_day": False,
                "reason": "Test workday based leave duration",
            }
            submitted = leave_service.submit(db, applicant_user, **request_data)
            assert submitted["days"] == 3
            assert db.scalar(
                select(func.coalesce(func.sum(LeaveRequestRecord.days), 0)).where(
                    LeaveRequestRecord.employee_id == applicant.id,
                    LeaveRequestRecord.id == UUID(submitted["id"]),
                    LeaveRequestRecord.status == "PENDING",
                )
            ) == Decimal("3")

            result = decide(db, manager_user, UUID(submitted["id"]), "APPROVE", None)
            assert result["status"] == "APPROVED"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == Decimal("3")
            assert db.scalar(
                select(LeaveTransaction).where(
                    LeaveTransaction.request_id == UUID(submitted["id"])
                )
            ).days == Decimal("3")
            rows = db.scalars(
                select(DailyAttendance)
                .where(
                    DailyAttendance.employee_id == applicant.id,
                    DailyAttendance.work_date.between(friday, monday),
                )
                .order_by(DailyAttendance.work_date)
            ).all()
            assert [(row.work_date.weekday(), row.status) for row in rows] == [
                (4, "on_leave"),
                (5, "on_leave"),
                (0, "on_leave"),
            ]
    finally:
        engine.dispose()


def test_submission_rejects_duration_that_counts_weekend_days():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, _, _, _, _, _, _ = _fixture(db)
            friday = date.today() + timedelta(days=20)
            while friday.weekday() != 4:
                friday += timedelta(days=1)
            monday = friday + timedelta(days=3)
            with pytest.raises(HTTPException) as invalid_duration:
                leave_service.submit(
                    db,
                    applicant_user,
                    leave_type="CL",
                    from_date=friday,
                    to_date=monday,
                    days=Decimal("4"),
                    half_day=False,
                    reason="Incorrect calendar day duration",
                )
            assert invalid_duration.value.status_code == 422
            assert "3 day(s)" in invalid_duration.value.detail
    finally:
        engine.dispose()


def test_approval_does_not_overwrite_finalized_or_manual_attendance():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, manager_user, applicant, _, _, _, request = _fixture(db)
            finalized_date = date.today() + timedelta(days=20)
            while finalized_date.weekday() != 4:
                finalized_date += timedelta(days=1)
            manual_date = finalized_date + timedelta(days=3)
            db.add_all([
                DailyAttendance(
                    employee_id=applicant.id,
                    work_date=finalized_date,
                    worked_minutes=480,
                    status="present",
                    source="manual",
                    finalized_at=datetime.now(),
                ),
                DailyAttendance(
                    employee_id=applicant.id,
                    work_date=manual_date,
                    worked_minutes=300,
                    status="half_day",
                    source="manual",
                    manual_override=True,
                    remarks="HR correction",
                ),
            ])
            request.from_date = finalized_date
            request.to_date = manual_date
            db.commit()

            decide(db, manager_user, request.id, "APPROVE", None)
            rows = db.scalars(
                select(DailyAttendance)
                .where(DailyAttendance.employee_id == applicant.id)
                .order_by(DailyAttendance.work_date)
            ).all()
            finalized = next(row for row in rows if row.work_date == finalized_date)
            manual = next(row for row in rows if row.work_date == manual_date)
            assert (finalized.status, finalized.worked_minutes) == ("present", 480)
            assert (manual.status, manual.worked_minutes, manual.remarks) == (
                "half_day", 300, "HR correction"
            )
    finally:
        engine.dispose()

def test_wrong_approver_cannot_decide_leave():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, _, _, _, _, balance, request = _fixture(db)
            impostor = User(email="impostor@example.test", account_status="ACTIVE")
            db.add(impostor)
            db.commit()
            with pytest.raises(HTTPException) as denied:
                decide(db, impostor, request.id, "APPROVE", None)
            assert denied.value.status_code == 403
            assert db.get(LeaveRequestRecord, request.id).status == "PENDING"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == 0
            assert db.scalar(
                select(DailyAttendance.id).where(
                    DailyAttendance.employee_id == request.employee_id
                )
            ) is None
    finally:
        engine.dispose()

def test_rejected_leave_does_not_consume_balance_and_cannot_be_redecided():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, manager_user, _, _, _, balance, request = _fixture(db)
            decide(db, manager_user, request.id, "REJECT", "Insufficient notice")
            assert db.get(LeaveRequestRecord, request.id).status == "REJECTED"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == 0
            assert db.scalar(
                select(DailyAttendance.id).where(
                    DailyAttendance.employee_id == request.employee_id
                )
            ) is None
            assert db.scalar(select(LeaveTransaction).where(LeaveTransaction.request_id == request.id)) is None
            with pytest.raises(HTTPException) as replay:
                decide(db, manager_user, request.id, "APPROVE", None)
            assert replay.value.status_code == 409
    finally:
        engine.dispose()

def test_canceling_pending_request_releases_reservation_and_approved_cannot_cancel():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, manager_user, applicant, _, policy, balance, request = _fixture(db)
            assert balance_payload(db, applicant.id, policy)[0]["available"] == 6.5
            request_cancellation(db, applicant_user, request.id, "Plans changed")
            assert db.get(LeaveRequestRecord, request.id).status == "CANCELLED"
            assert db.scalar(
                select(DailyAttendance.id).where(
                    DailyAttendance.employee_id == applicant.id,
                    DailyAttendance.work_date == request.from_date,
                )
            ) is None
            assert balance_payload(db, applicant.id, policy)[0]["available"] == 8.0
            second = LeaveRequestRecord(
                employee_id=applicant.id, policy_id=policy.id, leave_type="CL",
                from_date=date.today() + timedelta(days=24), to_date=date.today() + timedelta(days=24),
                days=Decimal("1.5"), half_day=False, reason="Family event", status="PENDING",
                current_approval_level=1, total_approval_levels=1, reporting_manager_employee_id=manager_user.employee.id,
            )
            db.add(second)
            db.commit()
            decide(db, manager_user, second.id, "APPROVE", None)
            approved = db.get(LeaveRequestRecord, second.id)
            assert approved.status == "APPROVED"
            with pytest.raises(HTTPException) as denied:
                request_cancellation(db, applicant_user, second.id, "Try to cancel approved")
            assert denied.value.status_code == 409
            assert balance_payload(db, applicant.id, policy)[0]["available"] == 6.5
            assert db.scalar(select(LeaveApprovalHistory).where(LeaveApprovalHistory.request_id == second.id, LeaveApprovalHistory.decision == "CANCEL_REQUESTED")) is None
    finally:
        engine.dispose()

def test_insufficient_balance_at_final_approval_rolls_back_status_and_ledger():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, manager_user, _, _, _, balance, request = _fixture(db)
            db.get(EmployeeLeaveBalance, balance.id).consumed = Decimal("7")
            db.commit()
            with pytest.raises(HTTPException) as denied:
                decide(db, manager_user, request.id, "APPROVE", None)
            assert denied.value.status_code == 409
            assert db.get(LeaveRequestRecord, request.id).status == "PENDING"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == Decimal("7")
            assert db.scalar(select(LeaveTransaction).where(LeaveTransaction.request_id == request.id)) is None
    finally:
        engine.dispose()


def test_submit_creates_pending_request_and_reserves_balance(monkeypatch):
    from app.services import leave_service

    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, _, applicant, manager, policy, _, existing_request = _fixture(db)
            existing_request.status = "CANCELLED"
            db.commit()
            # Use a deterministic future date and avoid dependence on project assignment.
            monkeypatch.setattr(leave_service, "project_manager_for_employee", lambda *_: None)
            start = date.today() + timedelta(days=30)
            while start.weekday() >= 5:
                start += timedelta(days=1)
            result = leave_service.submit(
                db, applicant_user, "CL", start, start, Decimal("1"), False,
                "Family event",
            )
            assert result["status"] == "PENDING"
            assert result["approval_level"] == 1
            assert result["employee_id"] == str(applicant.id)
            balance = balance_payload(db, applicant.id, policy)[0]
            assert balance["consumed"] == 0
            assert balance["pending"] == 1.0
            assert balance["available"] == 7.0
    finally:
        engine.dispose()

def test_submit_rejects_bad_duration_disabled_type_and_insufficient_balance(monkeypatch):
    from app.services import leave_service

    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, _, applicant, _, policy, balance, _ = _fixture(db)
            monkeypatch.setattr(leave_service, "project_manager_for_employee", lambda *_: None)
            start = date.today() + timedelta(days=25)
            while start.weekday() >= 5:
                start += timedelta(days=1)
            with pytest.raises(HTTPException) as bad_duration:
                leave_service.submit(db, applicant_user, "CL", start, start, Decimal("0.25"), False, "Bad unit")
            assert bad_duration.value.status_code == 422
            with pytest.raises(HTTPException) as disabled_type:
                leave_service.submit(db, applicant_user, "LOP", start, start, Decimal("1"), False, "Disabled")
            assert disabled_type.value.status_code == 422
            db.get(EmployeeLeaveBalance, balance.id).consumed = Decimal("7")
            db.commit()
            second_workday = start + timedelta(days=1)
            while second_workday.weekday() >= 5:
                second_workday += timedelta(days=1)
            with pytest.raises(HTTPException) as overdrawn:
                leave_service.submit(db, applicant_user, "CL", start, second_workday, Decimal("2"), False, "Too much")
            assert overdrawn.value.status_code == 409
            assert db.scalar(select(LeaveRequestRecord).where(LeaveRequestRecord.employee_id == applicant.id, LeaveRequestRecord.from_date == start)) is None
    finally:
        engine.dispose()


def test_sick_leave_is_unpaid_approved_without_balance_or_debit(monkeypatch):
    from app.services import leave_service

    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, manager_user, applicant, _, policy, balance, _ = _fixture(db)
            # The active policy intentionally does not list SL and has no SL balance.
            policy.advance_notice_days = 10
            db.commit()
            monkeypatch.setattr(leave_service, "project_manager_for_employee", lambda *_: None)
            sick_date = date.today() + timedelta(days=1)
            submitted = leave_service.submit(
                db, applicant_user, "SL", sick_date, sick_date, Decimal("1"),
                False, "Medical appointment",
            )
            assert submitted["status"] == "PENDING"
            assert submitted["pay_status"] == "UNPAID"
            request_id = UUID(submitted["id"])
            assert db.scalar(select(EmployeeLeaveBalance.id).where(
                EmployeeLeaveBalance.employee_id == applicant.id,
                EmployeeLeaveBalance.policy_id == policy.id,
                EmployeeLeaveBalance.leave_type == "SL",
            )) is None

            approved = decide(db, manager_user, request_id, "APPROVE", "Approved")
            assert approved["status"] == "APPROVED"
            assert approved["pay_status"] == "UNPAID"
            assert db.get(EmployeeLeaveBalance, balance.id).consumed == 0
            assert db.scalar(select(LeaveTransaction.id).where(
                LeaveTransaction.request_id == request_id,
            )) is None
            sick_attendance = db.scalar(
                select(DailyAttendance).where(
                    DailyAttendance.employee_id == applicant.id,
                    DailyAttendance.work_date == sick_date,
                )
            )
            assert sick_attendance is not None
            assert sick_attendance.status == "on_leave"
            assert sick_attendance.remarks == "Approved SL leave"
    finally:
        engine.dispose()


def test_new_policy_version_carries_same_year_leave_usage_forward():
    engine = _leave_db()
    try:
        with Session(engine) as db:
            _, _, applicant, _, old_policy, old_balance, old_request = _fixture(db)
            old_request.status = "APPROVED"
            old_balance.consumed = Decimal("1.5")
            db.add(
                LeaveTransaction(
                    employee_id=applicant.id,
                    balance_id=old_balance.id,
                    request_id=old_request.id,
                    transaction_type="DEBIT",
                    days=Decimal("1.5"),
                    transaction_date=date.today(),
                    idempotency_key=f"REQUEST:{old_request.id}:DEBIT",
                    remarks="Final leave approval",
                )
            )
            old_policy.active = False
            new_policy = LeavePolicy(
                financial_year_start=old_policy.financial_year_start,
                financial_year_end=old_policy.financial_year_end,
                version=2,
                effective_date=old_policy.effective_date,
                active=True,
                leave_types=["CL", "PL"],
                cl_annual_entitlement=Decimal("8"),
            )
            db.add(new_policy)
            db.flush()
            db.add(
                EmployeeLeaveBalance(
                    employee_id=applicant.id,
                    policy_id=new_policy.id,
                    leave_type="CL",
                    entitlement=Decimal("2.5"),
                    consumed=Decimal("0"),
                    pending=Decimal("0"),
                    adjustments=Decimal("0"),
                )
            )
            db.commit()

            cl = next(
                item for item in balance_payload(db, applicant.id, new_policy)
                if item["leave_type"] == "CL"
            )
            assert cl["entitlement"] == 2.5
            assert cl["consumed"] == 1.5
            assert cl["available"] == 1.0
    finally:
        engine.dispose()


def test_submit_enforces_future_dates_and_fixed_notice_boundaries(monkeypatch):
    engine = _leave_db()
    try:
        with Session(engine) as db:
            applicant_user, _, applicant, _, _, _, existing_request = _fixture(db)
            existing_request.status = "CANCELLED"
            db.commit()
            monkeypatch.setattr(leave_service, "project_manager_for_employee", lambda *_: None)
            today = date.today()
            with pytest.raises(HTTPException, match="after today"):
                leave_service.submit(db, applicant_user, "CL", today, today, Decimal("1"), False, "test")
            one_day = today + timedelta(days=3)
            while one_day.weekday() >= 5:
                one_day += timedelta(days=1)
            one_day -= timedelta(days=1)
            while one_day.weekday() >= 5:
                one_day -= timedelta(days=1)
            with pytest.raises(HTTPException, match="3 days in advance"):
                leave_service.submit(db, applicant_user, "CL", one_day, one_day, Decimal("1"), False, "test")
            one_day = today + timedelta(days=3)
            while one_day.weekday() >= 5:
                one_day += timedelta(days=1)
            assert leave_service.submit(db, applicant_user, "CL", one_day, one_day, Decimal("1"), False, "test")['status'] == "PENDING"
            two_day_start = today + timedelta(days=6)
            while two_day_start.weekday() >= 5:
                two_day_start += timedelta(days=1)
            two_day_end = two_day_start + timedelta(days=1)
            while two_day_end.weekday() >= 5:
                two_day_end += timedelta(days=1)
            assert leave_service.submit(db, applicant_user, "CL", two_day_start, two_day_end, Decimal("2"), False, "test")['status'] == "PENDING"
            short_notice_start = today + timedelta(days=5)
            while short_notice_start.weekday() >= 5:
                short_notice_start += timedelta(days=1)
            short_notice_end = short_notice_start + timedelta(days=1)
            while short_notice_end.weekday() >= 5:
                short_notice_end += timedelta(days=1)
            with pytest.raises(HTTPException, match="6 days in advance"):
                leave_service.submit(db, applicant_user, "CL", short_notice_start, short_notice_end, Decimal("2"), False, "test")
            assert db.query(LeaveRequestRecord).filter_by(employee_id=applicant.id, status="PENDING").count() == 2
    finally:
        engine.dispose()
