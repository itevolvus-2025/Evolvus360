"""Import all ORM models so Base.metadata is complete for Alembic."""

from app.models.hrms import (
    Department,
    Designation,
    EmailDispatchOutbox,
    EmployeeApprovalDecision,
    EmployeeBankDetails,
    EmployeeContactDetails,
    EmployeeDocuments,
    EmployeeEmploymentDetails,
    EmployeePersonalDetails,
    EmployeeSkillsAndInterests,
    Entity,
    OnboardingInvitation,
    PasswordResetToken,
    Permission,
    RefreshTokenSession,
    Role,
    RolePermission,
    User,
    UserRole,
    UserType,
)
from app.models.attendance import (
    AttendancePunch,
    AttendanceUploadLog,
    DailyAttendance,
    WorkSession,
    WorkSessionOtp,
)
from app.models.project import Project, ProjectAssignmentHistory, ProjectManager, ProjectMember
from app.models.leave import (
    EmployeeLeaveBalance,
    LeaveApprovalHistory,
    LeaveBalanceAdjustment,
    LeavePolicy,
    LeaveRequestRecord,
    LeaveTransaction,
)

__all__ = [
    "EmployeeApprovalDecision",
    "EmailDispatchOutbox",
    "User",
    "UserType",
    "Role",
    "Permission",
    "UserRole",
    "RolePermission",
    "RefreshTokenSession",
    "EmployeeEmploymentDetails",
    "EmployeePersonalDetails",
    "EmployeeContactDetails",
    "EmployeeBankDetails",
    "EmployeeDocuments",
    "EmployeeSkillsAndInterests",
    "Department",
    "Designation",
    "Entity",
    "OnboardingInvitation",
    "PasswordResetToken",
]
