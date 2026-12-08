"""Validation for the policy configuration supported by the leave engine."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException


BOOLEAN_FIELDS = {"prorata", "carry_forward_eligible", "encashment_eligible", "half_day_eligible", "exclude_holidays", "exclude_weekly_offs"}
NUMBER_FIELDS = {"annual_entitlement", "working_days_per_leave", "carry_forward_maximum", "carry_forward_expiry_months", "max_consecutive_days", "max_days", "eligibility_period_months"}
RULE_FIELDS = BOOLEAN_FIELDS | NUMBER_FIELDS | {"leave_type", "accrual_method", "accrual_frequency", "accrual_commencement_rule", "weekly_off_weekdays"}


def invalid(message):
    raise HTTPException(422, message)


def validate_policy(data):
    result = dict(data)
    name = data.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
        invalid("Policy name must contain 1 to 150 characters")
    result["name"] = name.strip()
    year = data.get("financial_year", "")
    if not isinstance(year, str) or not re.fullmatch(r"\d{4}-\d{4}", year):
        invalid("Financial year must use YYYY-YYYY")
    first, last = map(int, year.split("-"))
    if first < 1 or last != first + 1 or last > 9999:
        invalid("Financial year must contain consecutive valid years")
    start, end = data.get("effective_from"), data.get("effective_to")
    if not isinstance(start, date) or not isinstance(end, date) or start >= end:
        invalid("Effective start must precede effective end")
    if start < date(first, 4, 1) or end > date(last, 3, 31):
        invalid("Effective dates must fall within the April 1 to March 31 financial year")
    version = data.get("version")
    if version is not None and (type(version) is not int or version < 1):
        invalid("Policy version must be a positive integer")
    rules = data.get("rules")
    if not isinstance(rules, list) or not rules:
        invalid("At least one leave rule is required")
    normalized = []
    seen = set()
    for source in rules:
        if not isinstance(source, dict):
            invalid("Each leave rule must be an object")
        rule = dict(source)
        unknown = set(rule) - RULE_FIELDS
        if unknown:
            invalid(f"Unsupported policy fields: {', '.join(sorted(unknown))}")
        code = rule.get("leave_type")
        if not isinstance(code, str) or code.strip().upper() not in {"CL", "PL", "LWP"}:
            invalid("Supported leave types are CL, PL and LWP")
        code = code.strip().upper()
        if code in seen:
            invalid(f"Duplicate leave type: {code}")
        seen.add(code)
        rule["leave_type"] = code
        for field in BOOLEAN_FIELDS:
            if field in rule and type(rule[field]) is not bool:
                invalid(f"{code}: {field} must be true or false")
        numbers = {}
        for field in NUMBER_FIELDS:
            value = rule.get(field)
            if value is None:
                continue
            try:
                if isinstance(value, bool):
                    raise ValueError()
                number = Decimal(str(value))
                if not number.is_finite() or number < 0 or number > Decimal("999999.99"):
                    raise ValueError()
            except (InvalidOperation, ValueError, TypeError):
                invalid(f"{code}: {field} must be a finite non-negative decimal within storage limits")
            if field in {"eligibility_period_months", "carry_forward_expiry_months"} and number != number.to_integral_value():
                invalid(f"{code}: {field} must be a whole number of months")
            if field not in {"eligibility_period_months", "carry_forward_expiry_months"} and number != number.quantize(Decimal("0.01")):
                invalid(f"{code}: {field} supports at most two decimal places")
            if field in {"eligibility_period_months", "carry_forward_expiry_months"}:
                rule[field] = int(number)
            numbers[field] = number
        if rule.get("carry_forward_expiry_months") is not None:
            invalid(f"{code}: carry-forward expiry periods are not supported by the current engine")
        if not rule.get("carry_forward_eligible", False) and numbers.get("carry_forward_maximum", 0) != 0:
            invalid(f"{code}: carry-forward maximum requires carry-forward eligibility")
        weekdays = rule.get("weekly_off_weekdays", [])
        if not isinstance(weekdays, list) or any(type(day) is not int or day not in range(7) for day in weekdays):
            invalid(f"{code}: weekly-off weekdays must be integers from 0 to 6")
        method, frequency = rule.get("accrual_method"), rule.get("accrual_frequency")
        if code == "CL":
            if method != "ANNUAL_ENTITLEMENT" or frequency not in {"MONTHLY", "ANNUAL"}:
                invalid("CL requires ANNUAL_ENTITLEMENT with MONTHLY or ANNUAL frequency")
            if "annual_entitlement" not in numbers or rule.get("prorata") is not True:
                invalid("CL requires an annual entitlement and pro-rata allocation")
            if rule.get("carry_forward_eligible") or rule.get("encashment_eligible"):
                invalid("CL does not support carry-forward or encashment")
            if numbers.get("eligibility_period_months", 0) or numbers.get("working_days_per_leave", 0):
                invalid("CL does not support an eligibility delay or worked-day accrual")
        elif code == "PL":
            if method != "WORKING_DAYS" or frequency != "WORKING_DAYS":
                invalid("PL requires WORKING_DAYS method and frequency")
            if numbers.get("working_days_per_leave", 0) <= 0 or "eligibility_period_months" not in numbers:
                invalid("PL requires a positive worked-day threshold and eligibility months")
            if rule.get("accrual_commencement_rule") not in {"ON_ELIGIBILITY_DATE", "AFTER_ELIGIBILITY_DATE", "FROM_NEXT_DAY"}:
                invalid("Select an explicit supported PL accrual commencement rule")
            if numbers.get("annual_entitlement", 0) or rule.get("prorata"):
                invalid("PL worked-day accrual cannot include annual entitlement or pro-rata allocation")
        else:
            if method or frequency or numbers.get("annual_entitlement", 0) or numbers.get("working_days_per_leave", 0):
                invalid("LWP cannot accrue paid leave")
            if rule.get("carry_forward_eligible") or rule.get("encashment_eligible") or rule.get("prorata") or numbers.get("eligibility_period_months", 0):
                invalid("LWP does not support carry-forward, encashment, pro-rata or eligibility delay")
        normalized.append(rule)
    result["rules"] = normalized
    return result
