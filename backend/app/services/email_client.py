"""HTTP-only client for the independent centralized email service."""

import logging

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class EmailTemplateNotFoundError(RuntimeError):
    """Raised when the centralized email service reports a missing/inactive template."""


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict):
            detail = body.get("message") or body.get("detail")
            if isinstance(detail, str) and detail.strip():
                return detail.strip()[:200]
    except ValueError:
        pass
    return f"HTTP {response.status_code}"


def send_email_detailed(
    *,
    template_key: str | None = None,
    recipient: str,
    variables: dict | None = None,
    idempotency_key: str,
    subject: str | None = None,
    body: str | None = None,
) -> dict:
    settings = get_settings()
    api_key = (
        settings.email_service_api_key.get_secret_value()
        if settings.email_service_api_key
        else ""
    )
    if not api_key:
        raise RuntimeError("Central email service API key is not configured")
    timeout = httpx.Timeout(
        settings.email_service_timeout_seconds,
        connect=min(5, settings.email_service_timeout_seconds),
    )
    payload_body: dict = {
        "application_name": "EVOLVUS_HRMS",
        "to": [recipient],
    }
    if template_key:
        payload_body["template_key"] = template_key
        payload_body["variables"] = variables or {}
    if subject is not None:
        payload_body["subject"] = subject
    if body is not None:
        payload_body["body"] = body

    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"{settings.email_service_base_url.rstrip('/')}/api/v1/emails/send",
                headers={"X-API-Key": api_key, "Idempotency-Key": idempotency_key},
                json=payload_body,
            )
        if response.status_code == 404 and template_key:
            detail = _extract_error_detail(response)
            raise EmailTemplateNotFoundError(
                f"Email template '{template_key}' not found: {detail}"
            )
        response.raise_for_status()
        payload = response.json().get("data") or {}
        return {
            "delivered": payload.get("status") == "SENT",
            "error_code": payload.get("error_code"),
            "provider_message_id": payload.get("provider_message_id"),
            "email_id": payload.get("email_id"),
        }
    except EmailTemplateNotFoundError:
        raise
    except httpx.HTTPStatusError as exc:
        detail = _extract_error_detail(exc.response)
        logger.warning(
            "Central email service HTTP error",
            extra={"status_code": exc.response.status_code},
        )
        raise RuntimeError(
            f"Central email service error (HTTP {exc.response.status_code}): {detail}"
        ) from None
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "Central email service request failed",
            extra={"exception_type": type(exc).__name__},
        )
        raise RuntimeError(
            f"Central email service request failed ({type(exc).__name__})"
        ) from None


def send_email(
    *, template_key: str, recipient: str, variables: dict, idempotency_key: str
) -> tuple[bool, str | None]:
    result = send_email_detailed(
        template_key=template_key,
        recipient=recipient,
        variables=variables,
        idempotency_key=idempotency_key,
    )
    return bool(result["delivered"]), result["error_code"]
