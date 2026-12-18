"""Pydantic schemas for Notice Board management, delivery, and notifications."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.utils.html_sanitizer import html_to_plain_text, sanitize_notice_html


class RecipientSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    all_active_users: bool = False
    user_ids: list[UUID] = Field(default_factory=list)
    department_ids: list[UUID] = Field(default_factory=list)
    user_type_ids: list[UUID] = Field(default_factory=list)
    role_ids: list[UUID] = Field(default_factory=list)
    project_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def deduplicate_ids(self) -> RecipientSelection:
        self.user_ids = list(dict.fromkeys(self.user_ids))
        self.department_ids = list(dict.fromkeys(self.department_ids))
        self.user_type_ids = list(dict.fromkeys(self.user_type_ids))
        self.role_ids = list(dict.fromkeys(self.role_ids))
        self.project_ids = list(dict.fromkeys(self.project_ids))
        return self

    def has_any_criteria(self) -> bool:
        return bool(
            self.all_active_users
            or self.user_ids
            or self.department_ids
            or self.user_type_ids
            or self.role_ids
            or self.project_ids
        )


class NoticeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=50000)
    recipients: RecipientSelection = Field(default_factory=RecipientSelection)
    send_email: bool = True

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Notice title is required.")
        if len(trimmed) > 200:
            raise ValueError("Notice title must be 200 characters or fewer.")
        return trimmed

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        sanitized = sanitize_notice_html(value)
        if not html_to_plain_text(sanitized):
            raise ValueError("Notice message is required.")
        return sanitized


class NoticeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    message: str | None = Field(default=None, min_length=1, max_length=50000)
    recipients: RecipientSelection | None = None
    send_email: bool | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Notice title cannot be empty.")
        if len(trimmed) > 200:
            raise ValueError("Notice title must be 200 characters or fewer.")
        return trimmed

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str | None) -> str | None:
        if value is None:
            return None
        sanitized = sanitize_notice_html(value)
        if not html_to_plain_text(sanitized):
            raise ValueError("Notice message cannot be empty.")
        return sanitized


class NoticeDeactivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        return trimmed or None


class RecipientPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipients: RecipientSelection


class BulkNoticeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notices: list[NoticeCreate] = Field(min_length=1, max_length=25)


class BulkPublishRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notice_ids: list[UUID] = Field(min_length=1, max_length=25)


NoticeStatusFilter = Literal["DRAFT", "ACTIVE", "INACTIVE"]
EmployeeNoticeFilter = Literal["all", "unread", "read"]
