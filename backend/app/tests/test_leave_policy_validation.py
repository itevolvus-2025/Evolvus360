"""Policy validation and publication regression tests."""
from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from app.services import leave_service
from app.services.leave_policy_validation import validate_policy


def policy_data():
    return dict(name="Annual", financial_year="2026-2027", version=1,
                effective_from=date(2026, 4, 1), effective_to=date(2027, 3, 31),
                rules=[dict(leave_type="CL", annual_entitlement=8,
                            accrual_method="ANNUAL_ENTITLEMENT", accrual_frequency="MONTHLY", prorata=True)])


@pytest.mark.parametrize("field,value", [
    ("name", "  "), ("financial_year", "2026-2028"),
    ("effective_from", date(2026, 1, 1)), ("effective_to", date(2027, 4, 1)),
    ("effective_to", date(2026, 4, 1)), ("version", 0), ("rules", []),
])
def test_invalid_policy_information(field, value):
    data = policy_data()
    data[field] = value
    with pytest.raises(HTTPException) as error:
        validate_policy(data)
    assert error.value.status_code == 422


@pytest.mark.parametrize("field,value", [
    ("leave_type", "UNKNOWN"), ("annual_entitlement", -1), ("annual_entitlement", "NaN"),
    ("accrual_rate", -1), ("accrual_method", "MONTHLY"), ("accrual_method", None),
    ("eligibility_period_months", -1), ("eligibility_period_months", 1.5),
    ("carry_forward_maximum", -1), ("carry_forward_maximum", 4),
    ("carry_forward_expiry_months", 3), ("half_day_eligible", "yes"),
    ("prorata", False), ("encashment_eligible", True),
    ("employment_categories", ["PERMANENT"]), ("max_consecutive_days", -1),
])
def test_invalid_rule(field, value):
    data = policy_data()
    data["rules"][0][field] = value
    with pytest.raises(HTTPException):
        validate_policy(data)


@pytest.mark.parametrize("code", ["CL", "cl", " Cl "])
def test_duplicate_rule(code):
    data = policy_data()
    duplicate = deepcopy(data["rules"][0])
    duplicate["leave_type"] = code
    data["rules"].append(duplicate)
    with pytest.raises(HTTPException):
        validate_policy(data)


def test_valid_creation_and_canonical_code():
    data = policy_data()
    data["rules"][0]["leave_type"] = " cl "
    db = Mock()
    db.scalar.return_value = 0
    result = leave_service.create_policy(db, SimpleNamespace(id=uuid4()), data)
    assert result["status"] == "DRAFT"
    assert db.add.call_args.args[0].rules[0]["leave_type"] == "CL"
    db.commit.assert_called_once()


@pytest.mark.parametrize("conflicting,code,status", [
    (True, "cl", "PUBLISHED"), (False, "PL", "PUBLISHED"),
])
def test_publication_overlap(conflicting, code, status):
    policy = SimpleNamespace(id=uuid4(), status="DRAFT", **policy_data())
    other = SimpleNamespace(id=uuid4(), name="Other", status=status,
                            effective_from=date(2026, 7, 1), effective_to=date(2027, 3, 31),
                            rules=[{"leave_type": code}])
    db = Mock()
    db.get_bind.return_value.dialect.name = "postgresql"
    db.scalar.return_value = policy
    db.scalars.return_value.all.return_value = [other]
    if conflicting:
        with pytest.raises(HTTPException) as error:
            leave_service.publish_policy(db, policy.id)
        assert error.value.status_code == 409
        assert policy.status == "DRAFT"
        db.commit.assert_not_called()
    else:
        assert leave_service.publish_policy(db, policy.id)["status"] == "PUBLISHED"
    assert "pg_advisory_xact_lock" in str(db.execute.call_args.args[0])


def test_invalid_publication_does_not_mutate():
    data = policy_data()
    data["rules"] = []
    policy = SimpleNamespace(id=uuid4(), status="DRAFT", **data)
    db = Mock()
    db.scalar.return_value = policy
    with pytest.raises(HTTPException):
        leave_service.publish_policy(db, policy.id)
    assert policy.status == "DRAFT"
    db.commit.assert_not_called()


def test_invalid_edit_does_not_mutate():
    policy = SimpleNamespace(id=uuid4(), status="DRAFT", **policy_data())
    db = Mock()
    db.scalar.return_value = policy
    data = policy_data()
    data["rules"] = []
    with pytest.raises(HTTPException):
        leave_service.edit_draft_policy(db, policy.id, data)
    assert policy.rules
    db.commit.assert_not_called()


@pytest.mark.parametrize("status", ["PUBLISHED", "ARCHIVED"])
def test_non_draft_cannot_publish(status):
    db = Mock()
    policy = SimpleNamespace(id=uuid4(), status=status)
    db.scalar.return_value = policy
    with pytest.raises(HTTPException) as error:
        leave_service.publish_policy(db, policy.id)
    assert error.value.status_code == 409


def test_different_types_resolve_to_their_own_policy():
    cl = SimpleNamespace(rules=[{"leave_type": "CL"}])
    pl = SimpleNamespace(rules=[{"leave_type": "PL"}])
    db = Mock()
    db.scalars.return_value.all.return_value = [cl, pl]
    assert leave_service.active_policy(db, date(2026, 12, 1), "PL") is pl

@pytest.mark.parametrize("other_status,start,end,code", [
    ("ARCHIVED", date(2026, 4, 1), date(2027, 3, 31), "CL"),
    ("DRAFT", date(2026, 4, 1), date(2027, 3, 31), "CL"),
    ("PUBLISHED", date(2026, 4, 1), date(2026, 6, 30), "CL"),
    ("PUBLISHED", date(2026, 4, 1), date(2027, 3, 31), "PL"),
])
def test_publication_filters_non_conflicting_records(other_status, start, end, code):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.models.leave import LeavePolicy
    engine = create_engine("sqlite://")
    LeavePolicy.__table__.create(engine)
    with Session(engine) as db:
        other = LeavePolicy(**dict(policy_data(), name="Existing", effective_from=start,
                                  effective_to=end, rules=[{"leave_type": code}]),
                            status=other_status, created_by_user_id=uuid4())
        candidate = LeavePolicy(**dict(policy_data(), effective_from=date(2026, 7, 1)),
                                status="DRAFT", created_by_user_id=uuid4())
        db.add_all([other, candidate])
        db.commit()
        assert leave_service.publish_policy(db, candidate.id)["status"] == "PUBLISHED"
    engine.dispose()


def test_valid_pl_requires_explicit_commencement():
    data = policy_data()
    data["rules"] = [dict(leave_type="PL", accrual_method="WORKING_DAYS",
                          accrual_frequency="WORKING_DAYS", working_days_per_leave=20,
                          eligibility_period_months=11)]
    with pytest.raises(HTTPException):
        validate_policy(data)
    data["rules"][0]["accrual_commencement_rule"] = "AFTER_ELIGIBILITY_DATE"
    assert validate_policy(data)["rules"][0]["working_days_per_leave"] == 20


def test_postgresql_concurrent_publication():
    import os
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import text
    from sqlalchemy.orm import Session
    from app.database.session import get_engine
    from app.models.leave import LeavePolicy

    if os.environ.get("LEAVE_POLICY_POSTGRES_TEST") != "1":
        pytest.skip("Set LEAVE_POLICY_POSTGRES_TEST=1 for PostgreSQL integration")
    engine = get_engine()
    assert engine.dialect.name == "postgresql"
    schema = "leave_policy_test_" + uuid4().hex
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(text(f'CREATE TABLE "{schema}".leave_policies (LIKE public.leave_policies INCLUDING ALL)'))
    test_engine = engine.execution_options(schema_translate_map={None: schema})
    try:
        with Session(test_engine) as db:
            policies = [LeavePolicy(**dict(policy_data(), name=f"Concurrent {i}"),
                                    status="DRAFT", created_by_user_id=uuid4()) for i in range(2)]
            db.add_all(policies)
            db.commit()
            ids = [policy.id for policy in policies]
        barrier = Barrier(2)

        def publish(policy_id):
            with Session(test_engine) as db:
                db.execute(text("SET LOCAL lock_timeout = '5s'"))
                barrier.wait(timeout=10)
                try:
                    return leave_service.publish_policy(db, policy_id)["status"]
                except HTTPException as error:
                    db.rollback()
                    return error.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(publish, ids))
        assert outcomes.count("PUBLISHED") == 1
        assert outcomes.count(409) == 1
        with Session(test_engine) as db:
            assert sorted(row[0] for row in db.query(LeavePolicy.status).all()) == ["DRAFT", "PUBLISHED"]
    finally:
        # Remove only this test's uniquely generated schema.
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
