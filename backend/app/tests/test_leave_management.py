"""Focused leave business rule tests; no external database is needed."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.services import leave_service


def test_available_balance_includes_reservations_and_adjustments() -> None:
    balance = SimpleNamespace(
        opening=Decimal("2"),
        accrued=Decimal("8"),
        adjustments=Decimal("1.5"),
        used=Decimal("3"),
        pending=Decimal("2.5"),
    )
    assert leave_service.available(balance) == Decimal("6.0")


def test_published_policy_is_immutable_and_needs_new_version() -> None:
    published = SimpleNamespace(status="PUBLISHED")
    db = Mock()
    db.scalar.return_value = published
    with pytest.raises(HTTPException) as exc:
        leave_service.edit_draft_policy(
            db,
            uuid4(),
            {
                "name": "FY",
                "financial_year": "2026-2027",
                "effective_from": date(2026, 4, 1),
                "effective_to": date(2027, 3, 31),
                "rules": [],
            },
        )
    assert exc.value.status_code == 409
    db.commit.assert_not_called()


def test_archiving_only_changes_published_policy_status() -> None:
    policy = SimpleNamespace(status="PUBLISHED", id=uuid4())
    db = Mock()
    db.scalar.return_value = policy
    result = leave_service.archive_policy(db, policy.id)
    assert result["status"] == "ARCHIVED"
    assert policy.status == "ARCHIVED"
    db.commit.assert_called_once()


def test_draft_policy_edit_saves_rules_without_changing_version() -> None:
    policy = SimpleNamespace(id=uuid4(), status="DRAFT", version=3)
    db = Mock()
    db.scalar.return_value = policy
    rules = [{"leave_type": "CL", "annual_entitlement": 8, "accrual_method": "ANNUAL_ENTITLEMENT", "accrual_frequency": "MONTHLY", "prorata": True}]
    leave_service.edit_draft_policy(
        db,
        policy.id,
        {
            "name": "FY 26",
            "financial_year": "2026-2027",
            "effective_from": date(2026, 4, 1),
            "effective_to": date(2027, 3, 31),
            "rules": rules,
        },
    )
    assert policy.version == 3
    assert policy.rules == rules
    db.commit.assert_called_once()


def test_policy_calendar_excludes_configured_weekly_off_and_holiday() -> None:
    db = Mock()
    db.scalars.return_value.all.return_value = [
        SimpleNamespace(work_date=date(2026, 12, 10), status="holiday"),
        SimpleNamespace(work_date=date(2026, 12, 12), status="week_off"),
    ]
    amount = leave_service.calculate_chargeable_days(
        db,
        uuid4(),
        date(2026, 12, 10),
        date(2026, 12, 13),
        {"exclude_holidays": True, "exclude_weekly_offs": True},
    )
    assert amount == Decimal("2")


def test_half_day_must_be_allowed_and_single_day() -> None:
    with pytest.raises(HTTPException) as exc:
        leave_service.calculate_chargeable_days(
            Mock(),
            uuid4(),
            date(2026, 12, 10),
            date(2026, 12, 11),
            {"half_day_eligible": True},
            half_day=True,
        )
    assert exc.value.status_code == 422


def test_first_or_second_half_leave_reserves_half_a_chargeable_day() -> None:
    db = Mock()
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.all.return_value = []
    charge = leave_service.calculate_chargeable_days(
        db,
        uuid4(),
        date(2026, 12, 10),
        date(2026, 12, 10),
        {"half_day_eligible": True},
        half_day=True,
    )
    assert charge == Decimal("0.5")


@pytest.mark.parametrize("leave_type", ["CL", "PL"])
@pytest.mark.parametrize(
    ("half_day", "expected_days", "half_day_period"),
    [
        (False, Decimal("1"), None),
        (True, Decimal("0.5"), "FIRST_HALF"),
        (True, Decimal("0.5"), "SECOND_HALF"),
    ],
)
def test_leave_request_reserves_correct_amount_and_shift(
    monkeypatch, leave_type, half_day, expected_days, half_day_period
) -> None:
    employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=uuid4(),
        user_id=uuid4(),
        employment_start_date=date(2020, 1, 1),
        deleted_at=None,
        first_name="A",
        last_name="Employee",
        company_email="a@example.test",
        personal_email="a@example.test",
    )
    policy = SimpleNamespace(id=uuid4(), effective_to=date(2027, 3, 31))
    balance = SimpleNamespace(
        id=uuid4(),
        opening=Decimal("0"),
        accrued=Decimal("5"),
        adjustments=Decimal("0"),
        used=Decimal("0"),
        pending=Decimal("0"),
    )
    chain = [
        {
            "approver_user_id": str(uuid4()),
            "approver_name": "Manager",
            "approver_type": "REPORTING_MANAGER",
            "sequence": 1,
            "status": "PENDING",
            "mandatory": True,
        }
    ]
    monkeypatch.setattr(leave_service, "active_policy", lambda *_: policy)
    monkeypatch.setattr(leave_service, "_rule", lambda *_: {"half_day_eligible": True})
    monkeypatch.setattr(
        leave_service, "calculate_chargeable_days", lambda *_, **__: expected_days
    )
    monkeypatch.setattr(leave_service, "_balance", lambda *_, **__: balance)
    monkeypatch.setattr(leave_service, "build_approval_snapshot", lambda *_: chain)
    monkeypatch.setattr(leave_service, "_queue_notification", Mock(return_value=None))
    monkeypatch.setattr(leave_service, "_dispatch_notifications", Mock())
    added = []
    db = Mock()
    db.scalar.side_effect = [employee, None, None]
    db.add.side_effect = added.append

    def assign_id_on_flush():
        for row in added:
            if isinstance(row, leave_service.LeaveApplication) and row.id is None:
                row.id = uuid4()

    db.flush.side_effect = assign_id_on_flush
    db.get.return_value = None
    start = leave_service._company_today() + timedelta(days=2)

    result = leave_service.apply(
        db,
        SimpleNamespace(id=employee.user_id),
        {
            "leave_type": leave_type,
            "start_date": start,
            "end_date": start,
            "half_day": half_day,
            "half_day_period": half_day_period,
            "reason": "Appointment",
        },
    )

    reservation = next(
        row for row in added if isinstance(row, leave_service.LeaveTransaction)
    )
    application = next(
        row for row in added if isinstance(row, leave_service.LeaveApplication)
    )
    assert result["chargeable_days"] == str(expected_days)
    assert reservation.amount == expected_days
    assert balance.pending == expected_days
    assert application.half_day_period == half_day_period


def test_casual_leave_monthly_accrual_is_prorated_for_mid_month_joiner() -> None:
    amount = leave_service.calculate_cl_monthly_accrual(
        Decimal("8"), date(2026, 12, 16), date(2026, 4, 1), date(2026, 12, 31)
    )
    assert amount == Decimal("0.34")


def test_privilege_leave_accrues_only_after_configured_workday_threshold() -> None:
    assert leave_service.calculate_pl_workday_accrual(
        Decimal("39"), Decimal("20"), Decimal("0")
    ) == Decimal("1")


def test_privilege_leave_requires_configured_service_eligibility_period() -> None:
    joined = date(2026, 4, 1)
    assert not leave_service.privilege_leave_eligible(joined, 11, date(2027, 2, 28))
    assert leave_service.privilege_leave_eligible(joined, 11, date(2027, 3, 1))


def test_missing_l2_manager_notifies_hr_admin(monkeypatch) -> None:
    admin = SimpleNamespace(email="hr@example.test")
    employee = SimpleNamespace(id=uuid4(), first_name="Alex", last_name="Employee")
    db = Mock()
    db.scalar.return_value = admin
    queue = Mock(return_value=uuid4())
    dispatch = Mock()
    monkeypatch.setattr(leave_service, "_queue_notification", queue)
    monkeypatch.setattr(leave_service, "_dispatch_notifications", dispatch)
    leave_service._notify_unresolved_l2(db, employee)
    assert queue.call_args.args[2] == "hr@example.test"
    assert queue.call_args.kwargs["entity_type"] == "LEAVE_VALIDATION"
    db.rollback.assert_called_once()
    db.commit.assert_called_once()
    dispatch.assert_called_once()


def _pending_application(manager_ids: list[str]) -> SimpleNamespace:
    chain = [
        {
            "approver_user_id": manager_id,
            "approver_name": f"Manager {idx}",
            "approver_type": "PROJECT_MANAGER" if idx == 0 else "REPORTING_MANAGER",
            "sequence": idx + 1,
            "status": "PENDING" if idx == 0 else "WAITING",
            "mandatory": True,
        }
        for idx, manager_id in enumerate(manager_ids)
    ]
    return SimpleNamespace(
        id=uuid4(),
        status="PENDING",
        start_date=leave_service._company_today() + timedelta(days=2),
        end_date=leave_service._company_today() + timedelta(days=2),
        approval_chain=chain,
        employee_id=uuid4(),
        policy_id=uuid4(),
        leave_type="PL",
        chargeable_days=Decimal("1"),
        decided_at=None,
        rejection_remarks=None,
    )


def test_project_manager_approval_forwards_only_to_l2() -> None:
    pm_id, l2_id = str(uuid4()), str(uuid4())
    app = _pending_application([pm_id, l2_id])
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    result = leave_service.decide(
        db, SimpleNamespace(id=UUID(pm_id)), app.id, True, None
    )
    assert result["status"] == "PENDING"
    assert [s["status"] for s in result["approval_chain"]] == ["APPROVED", "PENDING"]


def test_additional_manager_approval_is_sequential_before_l2() -> None:
    pm_id, additional_id, l2_id = (str(uuid4()) for _ in range(3))
    app = _pending_application([pm_id, additional_id, l2_id])
    app.approval_chain[1]["approver_type"] = "ADDITIONAL_MANAGER"
    app.approval_chain[0]["status"] = "APPROVED"
    app.approval_chain[1]["status"] = "PENDING"
    app.approval_chain[2]["status"] = "WAITING"
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None

    result = leave_service.decide(
        db, SimpleNamespace(id=UUID(additional_id)), app.id, True, "Reviewed"
    )

    assert result["status"] == "PENDING"
    assert [step["status"] for step in result["approval_chain"]] == [
        "APPROVED",
        "APPROVED",
        "PENDING",
    ]
    assert result["approval_chain"][1]["remarks"] == "Reviewed"


def test_request_without_pm_can_be_finally_approved_by_l2() -> None:
    manager_id = str(uuid4())
    app = _pending_application([manager_id])
    app.approval_chain[0]["approver_type"] = "REPORTING_MANAGER"
    balance = SimpleNamespace(
        id=uuid4(),
        pending=Decimal("1"),
        used=Decimal("0"),
        employee_id=app.employee_id,
        policy_id=app.policy_id,
        leave_type="PL",
    )
    db = Mock()
    db.scalar.side_effect = [app, None, None, balance]
    db.get.return_value = None
    result = leave_service.decide(
        db, SimpleNamespace(id=UUID(manager_id)), app.id, True, None
    )
    assert result["status"] == "APPROVED"
    assert balance.pending == Decimal("0")
    assert balance.used == Decimal("1")
    assert db.add.call_count == 2


def test_unauthorized_manager_cannot_approve_current_level() -> None:
    app = _pending_application([str(uuid4()), str(uuid4())])
    db = Mock()
    db.scalar.return_value = app
    with pytest.raises(HTTPException) as exc:
        leave_service.decide(db, SimpleNamespace(id=uuid4()), app.id, True, None)
    assert exc.value.status_code == 403
    db.commit.assert_not_called()


def test_pm_rejection_terminates_and_releases_reservation_once(monkeypatch) -> None:
    manager_id = str(uuid4())
    app = _pending_application([manager_id, str(uuid4())])
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    release = Mock()
    monkeypatch.setattr(leave_service, "_release", release)
    result = leave_service.decide(
        db, SimpleNamespace(id=UUID(manager_id)), app.id, False, "Coverage needed"
    )
    assert result["status"] == "REJECTED"
    assert result["approval_chain"][1]["status"] == "SKIPPED"
    release.assert_called_once_with(db, app)


def test_reservation_release_is_idempotent() -> None:
    balance = SimpleNamespace(
        id=uuid4(),
        pending=Decimal("2"),
        employee_id=uuid4(),
        policy_id=uuid4(),
        leave_type="PL",
    )
    app = SimpleNamespace(
        id=uuid4(),
        employee_id=balance.employee_id,
        policy_id=balance.policy_id,
        leave_type="PL",
        chargeable_days=Decimal("1"),
    )
    db = Mock()
    db.scalar.side_effect = [None, balance, uuid4()]
    leave_service._release(db, app)
    leave_service._release(db, app)
    assert balance.pending == Decimal("1")
    assert db.add.call_count == 1


def test_pm_cannot_act_again_after_forwarding_to_l2() -> None:
    pm_id, l2_id = str(uuid4()), str(uuid4())
    app = _pending_application([pm_id, l2_id])
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    leave_service.decide(db, SimpleNamespace(id=UUID(pm_id)), app.id, True, None)
    with pytest.raises(HTTPException) as exc:
        leave_service.decide(db, SimpleNamespace(id=UUID(pm_id)), app.id, True, None)
    assert exc.value.status_code == 403


def test_l2_rejection_terminates_after_pm_approval(monkeypatch) -> None:
    pm_id, l2_id = str(uuid4()), str(uuid4())
    app = _pending_application([pm_id, l2_id])
    app.approval_chain[0]["status"] = "APPROVED"
    app.approval_chain[1]["status"] = "PENDING"
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    release = Mock()
    monkeypatch.setattr(leave_service, "_release", release)
    result = leave_service.decide(
        db, SimpleNamespace(id=UUID(l2_id)), app.id, False, "Please reschedule"
    )
    assert result["status"] == "REJECTED"
    assert result["approval_chain"][0]["status"] == "APPROVED"
    assert result["approval_chain"][1]["status"] == "REJECTED"
    release.assert_called_once_with(db, app)


def _wfh_request(manager_id: str, *, period: str = "FULL_DAY") -> SimpleNamespace:
    tomorrow = leave_service._company_today() + timedelta(days=2)
    return SimpleNamespace(
        id=uuid4(),
        employee_id=uuid4(),
        status="PENDING",
        start_date=tomorrow,
        end_date=tomorrow,
        request_period=period,
        reason="Remote work",
        approval_chain=[
            {
                "approver_user_id": manager_id,
                "approver_name": "L2",
                "approver_type": "REPORTING_MANAGER",
                "sequence": 1,
                "status": "PENDING",
                "mandatory": True,
            }
        ],
        decided_at=None,
        expired_at=None,
    )


def test_wfh_without_pm_routes_directly_to_l2_and_records_half_day_attendance(
    monkeypatch,
) -> None:
    l2_id = str(uuid4())
    app = _wfh_request(l2_id, period="SECOND_HALF")
    db = Mock()
    db.scalar.side_effect = [app, None, None, None]
    db.get.return_value = None
    monkeypatch.setattr(leave_service, "_queue_notification", Mock(return_value=None))
    monkeypatch.setattr(leave_service, "_dispatch_notifications", Mock())

    result = leave_service.decide_wfh(
        db, SimpleNamespace(id=UUID(l2_id)), app.id, True, "Approved"
    )

    assert result["status"] == "APPROVED"
    attendance = next(
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], leave_service.WfhAttendance)
    )
    assert attendance.request_period == "SECOND_HALF"
    assert attendance.application_id == app.id


def test_wfh_requires_enabled_pm_and_l2_levels_even_if_admin_marked_optional() -> None:
    pm_user_id, l2_user_id = uuid4(), uuid4()
    pm_employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=uuid4(), user_id=pm_user_id, first_name="Project", last_name="Manager"
    )
    l2_employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=uuid4(), user_id=l2_user_id, first_name="Reporting", last_name="Manager"
    )
    employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=uuid4(),
        reporting_manager_employee_id=l2_employee.id,
        first_name="A",
        last_name="Employee",
    )
    levels = [
        SimpleNamespace(approver_type="PROJECT_MANAGER", enabled=True, mandatory=False),
        SimpleNamespace(
            approver_type="REPORTING_MANAGER", enabled=True, mandatory=False
        ),
    ]
    db = Mock()
    db.scalars.side_effect = [
        Mock(all=Mock(return_value=levels)),
        Mock(all=Mock(return_value=[SimpleNamespace(project_id=uuid4())])),
    ]
    db.scalar.return_value = SimpleNamespace(manager_employee_id=pm_employee.id)
    db.get.side_effect = [pm_employee, l2_employee]

    chain = leave_service.build_approval_snapshot(
        db, employee, date(2026, 12, 10), mandatory_pm_l2=True
    )

    assert [step["approver_type"] for step in chain] == [
        "PROJECT_MANAGER",
        "REPORTING_MANAGER",
    ]
    assert all(step["mandatory"] for step in chain)
    assert [step["status"] for step in chain] == ["PENDING", "WAITING"]


def test_wfh_unauthorized_user_cannot_approve_snapshot() -> None:
    app = _wfh_request(str(uuid4()))
    db = Mock()
    db.scalar.return_value = app

    with pytest.raises(HTTPException) as exc:
        leave_service.decide_wfh(db, SimpleNamespace(id=uuid4()), app.id, True, None)

    assert exc.value.status_code == 403
    db.commit.assert_not_called()


def test_wfh_half_day_rejects_ambiguous_date_range() -> None:
    employee = SimpleNamespace(id=uuid4(), employment_status="ACTIVE")
    db = Mock()
    db.scalar.return_value = employee
    with pytest.raises(HTTPException) as exc:
        leave_service.submit_wfh(
            db,
            SimpleNamespace(id=uuid4()),
            {
                "start_date": date(2026, 12, 10),
                "end_date": date(2026, 12, 11),
                "request_period": "FIRST_HALF",
                "reason": "Work from home",
            },
        )
    assert exc.value.status_code == 422
    db.add.assert_not_called()


def test_wfh_submission_rejects_an_overlapping_pending_leave() -> None:
    employee = SimpleNamespace(id=uuid4(), employment_status="ACTIVE")
    db = Mock()
    db.scalar.side_effect = [employee, uuid4(), None]
    with pytest.raises(HTTPException) as exc:
        leave_service.submit_wfh(
            db,
            SimpleNamespace(id=uuid4()),
            {
                "start_date": date(2026, 12, 10),
                "end_date": date(2026, 12, 10),
                "request_period": "FULL_DAY",
                "reason": "Work from home",
            },
        )
    assert exc.value.status_code == 409
    db.add.assert_not_called()


def test_wfh_submission_snapshots_approvers_and_queues_existing_email_notifications(
    monkeypatch,
) -> None:
    actor_id, manager_id = uuid4(), uuid4()
    employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=uuid4(),
        user_id=actor_id,
        first_name="A",
        last_name="Employee",
        company_email="a@example.test",
        personal_email="a@example.test",
    )
    chain = [
        {
            "approver_user_id": str(manager_id),
            "approver_name": "Manager",
            "approver_type": "REPORTING_MANAGER",
            "sequence": 1,
            "status": "PENDING",
            "mandatory": True,
        }
    ]
    monkeypatch.setattr(
        leave_service, "build_approval_snapshot", lambda *_, **__: chain
    )
    dispatch_ids = [uuid4(), uuid4()]
    queue = Mock(side_effect=dispatch_ids)
    dispatch = Mock()
    monkeypatch.setattr(leave_service, "_queue_notification", queue)
    monkeypatch.setattr(leave_service, "_dispatch_notifications", dispatch)
    added = []
    db = Mock()
    db.scalar.side_effect = [employee, None, None]
    db.add.side_effect = added.append

    def assign_id_on_flush():
        for row in added:
            if isinstance(row, leave_service.WfhApplication) and row.id is None:
                row.id = uuid4()

    db.flush.side_effect = assign_id_on_flush
    db.get.return_value = SimpleNamespace(email="manager@example.test")
    start = leave_service._company_today() + timedelta(days=3)

    result = leave_service.submit_wfh(
        db,
        SimpleNamespace(id=actor_id),
        {
            "start_date": start,
            "end_date": start,
            "request_period": "FIRST_HALF",
            "reason": "Home repair",
        },
    )

    assert result["status"] == "PENDING"
    assert result["approval_chain"] == chain
    assert any(isinstance(row, leave_service.WfhApplication) for row in added)
    assert queue.call_count == 2
    assert all(
        call.kwargs["entity_type"] == "WFH_APPLICATION" for call in queue.call_args_list
    )
    dispatch.assert_called_once_with(dispatch_ids)


def test_employee_history_query_unions_leave_and_wfh_with_server_pagination() -> None:
    db = Mock()
    db.scalar.side_effect = [SimpleNamespace(id=uuid4()), 0]
    db.execute.return_value.all.return_value = []

    result = leave_service.list_my_requests(
        db,
        SimpleNamespace(id=uuid4()),
        2,
        10,
        status_filter="PENDING",
        from_date=date(2026, 12, 1),
    )

    sql = str(db.execute.call_args.args[0].compile(dialect=postgresql.dialect()))
    assert "UNION ALL" in sql
    assert "leave_and_wfh_requests" in sql
    assert result["page"] == 2
    assert result["total_records"] == 0


def test_cancelled_wfh_does_not_write_attendance(monkeypatch) -> None:
    employee_id, actor_id = uuid4(), uuid4()
    employee = SimpleNamespace(
        employment_status="ACTIVE",
        id=employee_id,
        user_id=actor_id,
        company_email=None,
        personal_email="person@example.test",
    )
    app = _wfh_request(str(uuid4()))
    app.employee_id = employee_id
    db = Mock()
    db.scalar.side_effect = [employee, app]
    monkeypatch.setattr(leave_service, "_queue_notification", Mock(return_value=None))

    result = leave_service.cancel_wfh(db, SimpleNamespace(id=actor_id), app.id)

    assert result["status"] == "CANCELLED"
    assert not any(
        isinstance(call.args[0], leave_service.WfhAttendance)
        for call in db.add.call_args_list
    )


def test_wfh_approval_advance_preserves_additional_manager_order() -> None:
    pm_id, additional_id, l2_id = (str(uuid4()) for _ in range(3))
    app = _pending_application([pm_id, additional_id, l2_id])
    app.approval_chain[1]["approver_type"] = "ADDITIONAL_MANAGER"
    app.approval_chain[1]["status"] = "WAITING"
    app.approval_chain[2]["status"] = "WAITING"

    first, next_step, done = leave_service.advance_approval_snapshot(
        app,
        SimpleNamespace(id=UUID(pm_id)),
        True,
        "Reviewed",
        leave_service.datetime.now(leave_service.UTC),
    )
    app.approval_chain = first
    second, next_step2, done2 = leave_service.advance_approval_snapshot(
        app,
        SimpleNamespace(id=UUID(additional_id)),
        True,
        None,
        leave_service.datetime.now(leave_service.UTC),
    )

    assert next_step["approver_user_id"] == additional_id
    assert next_step2["approver_user_id"] == l2_id
    assert done is False and done2 is False
    assert [step["status"] for step in second] == ["APPROVED", "APPROVED", "PENDING"]


def test_rejected_wfh_does_not_create_attendance_or_leave_transactions(
    monkeypatch,
) -> None:
    manager_id = str(uuid4())
    app = _wfh_request(manager_id)
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    monkeypatch.setattr(leave_service, "_queue_notification", Mock(return_value=None))
    monkeypatch.setattr(leave_service, "_dispatch_notifications", Mock())

    result = leave_service.decide_wfh(
        db, SimpleNamespace(id=UUID(manager_id)), app.id, False, "Not approved"
    )

    assert result["status"] == "REJECTED"
    assert not any(
        isinstance(call.args[0], leave_service.WfhAttendance)
        for call in db.add.call_args_list
    )
    assert not any(
        isinstance(call.args[0], leave_service.LeaveTransaction)
        for call in db.add.call_args_list
    )


def test_expiration_fallback_makes_request_non_actionable(monkeypatch) -> None:
    app = _pending_application([str(uuid4())])
    app.start_date = leave_service._company_today() - timedelta(days=1)
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    release = Mock()
    monkeypatch.setattr(leave_service, "_release", release)
    with pytest.raises(HTTPException) as exc:
        leave_service.decide(db, SimpleNamespace(id=uuid4()), app.id, True, None)
    assert exc.value.status_code == 409
    assert app.status == "EXPIRED"
    assert app.approval_chain[0]["status"] == "SKIPPED"
    release.assert_called_once_with(db, app)
    db.commit.assert_called_once()


def test_workflow_level_admin_preserves_dates_and_mandatory_flag() -> None:
    user_id = uuid4()
    user = SimpleNamespace(id=user_id)
    db = Mock()
    db.get.return_value = user
    data = {
        "sequence": 2,
        "approver_type": "ADDITIONAL_MANAGER",
        "manager_user_id": user_id,
        "mandatory": False,
        "enabled": True,
        "effective_from": date(2026, 12, 1),
        "effective_to": None,
    }
    result = leave_service.save_workflow_level(db, data)
    saved = db.add.call_args.args[0]
    assert result["approver_type"] == "ADDITIONAL_MANAGER"
    assert saved.mandatory is False
    assert saved.effective_from == date(2026, 12, 1)
    db.commit.assert_called_once()


def test_year_end_carry_forward_caps_balance_and_expires_remainder() -> None:
    policy_id, employee_id = uuid4(), uuid4()
    policy = SimpleNamespace(
        id=policy_id,
        name="Standard Leave",
        effective_to=date(2027, 3, 31),
        rules=[
            {
                "leave_type": "PL",
                "carry_forward_eligible": True,
                "carry_forward_maximum": 3,
            }
        ],
    )
    next_policy = SimpleNamespace(id=uuid4(), rules=[{"leave_type": "PL"}])
    old_balance = SimpleNamespace(
        id=uuid4(),
        employee_id=employee_id,
        policy_id=policy_id,
        leave_type="PL",
        opening=Decimal("0"),
        accrued=Decimal("5"),
        used=Decimal("0"),
        pending=Decimal("0"),
        adjustments=Decimal("0"),
    )
    new_balance = SimpleNamespace(
        id=uuid4(),
        opening=Decimal("0"),
        accrued=Decimal("0"),
        used=Decimal("0"),
        pending=Decimal("0"),
        adjustments=Decimal("0"),
    )
    db = Mock()
    db.scalars.side_effect = [
        SimpleNamespace(all=Mock(return_value=[policy])),
        SimpleNamespace(all=Mock(return_value=[old_balance])),
    ]
    db.scalar.side_effect = [next_policy, None, new_balance]
    processed = leave_service.process_policy_year_end(db, policy.effective_to)
    assert processed == 1
    assert old_balance.adjustments == Decimal("-5")
    assert new_balance.opening == Decimal("3")
    transactions = [call.args[0] for call in db.add.call_args_list]
    assert [t.amount for t in transactions] == [
        Decimal("-3"),
        Decimal("3"),
        Decimal("-2"),
        Decimal("0"),
    ]
    assert leave_service.calculate_pl_workday_accrual(
        Decimal("40"), Decimal("20"), Decimal("1")
    ) == Decimal("1")


def test_report_balance_utilization_is_server_filtered(monkeypatch):
    expected = {
        "items": [],
        "page": 1,
        "page_size": 20,
        "total_records": 0,
        "total_pages": 0,
    }
    loader = Mock(return_value=expected)
    monkeypatch.setattr(leave_service, "list_admin_balances", loader)
    dept = uuid4()
    assert (
        leave_service.list_report(Mock(), "UTILIZATION", 1, 20, department_id=dept)
        == expected
    )
    assert loader.call_args.kwargs["leave_types"] == {"CL", "PL"}
    assert loader.call_args.kwargs["department_id"] == dept


def test_pending_report_uses_admin_scope_and_date_filters(monkeypatch):
    expected = {
        "items": [],
        "page": 2,
        "page_size": 5,
        "total_records": 0,
        "total_pages": 0,
    }
    loader = Mock(return_value=expected)
    monkeypatch.setattr(leave_service, "list_applications", loader)
    assert leave_service.list_report(Mock(), "PENDING", 2, 5) == expected
    assert loader.call_args.kwargs["admin"] is True
    assert loader.call_args.kwargs["actor"] is None
    assert loader.call_args.kwargs["status_filter"] == "PENDING"


def _role_actor(code):
    return SimpleNamespace(id=uuid4(), role_assignments=[SimpleNamespace(role=SimpleNamespace(
        role_code=code, role_name=code, is_active=True, is_deleted=False,
        permissions=["User Management"],
    ))])


@pytest.mark.parametrize("service", [leave_service.decide, leave_service.decide_wfh])
@pytest.mark.parametrize("approve", [True, False])
@pytest.mark.parametrize("role", ["SUPER_ADMIN", "HR", "MANAGER"])
def test_unassigned_roles_cannot_decide(service, approve, role):
    app = _pending_application([str(uuid4())])
    db = Mock()
    db.scalar.return_value = app
    with pytest.raises(HTTPException) as exc:
        service(db, _role_actor(role), app.id, approve, "Reviewed")
    assert exc.value.status_code == 403
    assert app.status == "PENDING"
    db.commit.assert_not_called()


@pytest.mark.parametrize("service", [leave_service.apply, leave_service.submit_wfh, leave_service.cancel_application])
def test_profileless_super_admin_receives_error(service):
    db = Mock()
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as exc:
        service(db, _role_actor("SUPER_ADMIN"), {})
    assert exc.value.status_code == 403
    assert "employee profile" in exc.value.detail
    db.commit.assert_not_called()


@pytest.mark.parametrize("service", [leave_service.apply, leave_service.submit_wfh])
@pytest.mark.parametrize("employment_status", ["INACTIVE", "TERMINATED"])
def test_inactive_employment_cannot_submit(service, employment_status):
    db = Mock()
    db.scalar.return_value = SimpleNamespace(employment_status=employment_status)
    with pytest.raises(HTTPException) as exc:
        service(db, _role_actor("EMPLOYEE"), {})
    assert exc.value.status_code == 403
    assert "Active employment" in exc.value.detail
    db.add.assert_not_called()


@pytest.mark.parametrize("service", [leave_service.decide, leave_service.decide_wfh])
def test_repeated_rejection_is_not_decided_twice(service, monkeypatch):
    actor = _role_actor("SUPER_ADMIN")
    app = _pending_application([str(actor.id), str(uuid4())])
    db = Mock()
    db.scalar.return_value = app
    db.get.return_value = None
    monkeypatch.setattr(leave_service, "_release", Mock())
    service(db, actor, app.id, False, "Rejected")
    with pytest.raises(HTTPException) as exc:
        service(db, actor, app.id, False, "Rejected again")
    assert exc.value.status_code == 409
    assert db.commit.call_count == 1
    assert app.approval_chain[1]["status"] == "SKIPPED"


@pytest.mark.parametrize("role", ["SUPER_ADMIN", "HR", "MANAGER"])
@pytest.mark.parametrize("service", [leave_service.list_applications, leave_service.list_wfh_applications])
def test_approval_queue_always_filters_assigned_actor(service, role):
    actor = _role_actor(role)
    db = Mock()
    db.scalar.return_value = 0
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.all.return_value = []
    service(db, actor, 1, 20, manager=True)
    query_call = db.execute.call_args if service is leave_service.list_applications else db.scalars.call_args
    query = query_call.args[0].compile(dialect=postgresql.dialect())
    assert "@>" in str(query)
    assert [{"approver_user_id": str(actor.id), "status": "PENDING"}] in query.params.values()


@pytest.mark.parametrize("service", [leave_service.list_applications, leave_service.list_wfh_applications])
def test_admin_listing_retains_broad_visibility(service):
    db = Mock()
    db.scalar.return_value = 0
    db.scalars.return_value.all.return_value = []
    db.execute.return_value.all.return_value = []
    service(db, _role_actor("SUPER_ADMIN"), 1, 20, admin=True)
    query_call = db.execute.call_args if service is leave_service.list_applications else db.scalars.call_args
    query = query_call.args[0].compile(dialect=postgresql.dialect())
    assert "@>" not in str(query)


@pytest.mark.parametrize("role,allowed", [("SUPER_ADMIN", True), ("HR", True), ("EMPLOYEE", False)])
def test_leave_admin_dependency_rejects_unrelated_user_management(role, allowed):
    from app.api.v1.endpoints.leave import Admin
    dependency = Admin.__metadata__[0].dependency
    actor = _role_actor(role)
    if allowed:
        assert dependency(actor) is actor
    else:
        with pytest.raises(HTTPException) as exc:
            dependency(actor)
        assert exc.value.status_code == 403
