"""Request schemas for organizational master data and employee hierarchy."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DepartmentCreate(_StrictInput):
    name: str = Field(min_length=1, max_length=150)
    code: str = Field(min_length=1, max_length=50)
    description: str | None = None


class DepartmentUpdate(_StrictInput):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    code: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_update_value(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class DesignationCreate(_StrictInput):
    designation_name: str = Field(min_length=1, max_length=150)
    description: str | None = None


class DesignationUpdate(_StrictInput):
    designation_name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_update_value(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class UserTypeCreate(_StrictInput):
    type_name: str = Field(min_length=1, max_length=100)


class UserTypeUpdate(_StrictInput):
    type_name: str | None = Field(default=None, min_length=1, max_length=100)
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_update_value(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self


class UserTypeAssignment(_StrictInput):
    user_type_id: UUID | None


class EmployeeOrganizationUpdate(_StrictInput):
    department_id: UUID | None = None
    designation_id: UUID | None = None
    reporting_manager_employee_id: UUID | None = None

    @model_validator(mode="after")
    def require_update_value(self):
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided")
        return self
