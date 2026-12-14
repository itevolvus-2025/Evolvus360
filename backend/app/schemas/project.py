"""Project API schemas."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.auth import ApiResponse


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None

    @field_validator("project_name")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Project name cannot be blank")
        return value.strip()

    @model_validator(mode="after")
    def valid_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("End date cannot precede start date")
        return self


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def validate_change(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        name = self.project_name
        if "project_name" in self.model_fields_set and name is None:
            raise ValueError("Project name cannot be null")
        if name is not None and not name.strip():
            raise ValueError("Project name cannot be blank")
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("End date cannot precede start date")
        return self


class ProjectCreate(ProjectInput):
    manager_employee_ids: list[UUID] = Field(default_factory=list)
    employee_ids: list[UUID] = Field(default_factory=list)


class EmployeeBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_ids: list[UUID] = Field(min_length=1)
    reason: str | None = None


class ManagerBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manager_employee_ids: list[UUID] = Field(min_length=1)


class ProjectStatus(BaseModel):
    status: Literal["ACTIVE", "INACTIVE", "COMPLETED", "ON_HOLD"]


class ProjectListAssignment(BaseModel):
    employee_id: UUID
    employee_code: str | None = None
    name: str
    assigned_at: datetime
    is_active: bool = True


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    project_name: str
    description: str | None
    start_date: date | None
    end_date: date | None
    status: str
    created_by_user_id: UUID
    created_at: datetime
    updated_at: datetime
    managers: list[ProjectListAssignment] = Field(default_factory=list)
    members: list[ProjectListAssignment] = Field(default_factory=list)


class ProjectSummary(BaseModel):
    total: int
    active: int
    completed: int


class ProjectListResponse(ApiResponse[list[ProjectOut]]):
    page: int
    size: int
    total: int
    summary: ProjectSummary | None = None
