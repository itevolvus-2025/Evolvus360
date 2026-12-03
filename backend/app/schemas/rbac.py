"""Validated payloads for normalized permission and role assignments."""

import re
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class PermissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_code: str = Field(min_length=3, max_length=100)
    permission_name: str = Field(min_length=1, max_length=150)
    module_name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=4000)

    @field_validator("permission_code")
    @classmethod
    def validate_permission_code(cls, value: str) -> str:
        code = value.strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:[._][a-z0-9]+)*", code):
            raise ValueError("Permission codes must use lowercase dotted identifiers")
        return code

    @field_validator("permission_name", "module_name")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank")
        return value


class PermissionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_name: str | None = Field(default=None, min_length=1, max_length=150)
    module_name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=4000)

    @field_validator("permission_name", "module_name")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank")
        return value

    @model_validator(mode="after")
    def require_update_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Provide permission metadata to update")
        return self


class PermissionIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    permission_ids: list[UUID] = Field(min_length=1, max_length=200)

    @field_validator("permission_ids")
    @classmethod
    def unique_permission_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Permission IDs must not contain duplicates")
        return value


class ReplacePermissionIds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permission_ids: list[UUID] = Field(default_factory=list, max_length=200)

    @field_validator("permission_ids")
    @classmethod
    def unique_permission_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Permission IDs must not contain duplicates")
        return value


class MenuIds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menu_ids: list[UUID] = Field(default_factory=list, max_length=200)

    @field_validator("menu_ids")
    @classmethod
    def unique_menu_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Menu IDs must not contain duplicates")
        return value


class RoleIds(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("role_ids")
    @classmethod
    def unique_role_ids(cls, value: list[UUID]) -> list[UUID]:
        if len(value) != len(set(value)):
            raise ValueError("Role IDs must not contain duplicates")
        return value
