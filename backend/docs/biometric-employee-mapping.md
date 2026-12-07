# Smart Office employee mapping

The first Smart Office `.xlsx` upload must contain text columns named `Employee Code` and `Employee Name`. Code cells must be stored as Excel text; numeric cells are rejected because leading zeros may already have been lost. Preview accepts up to 10 MB and 50,000 rows.

`POST /biometric-mapping/preview` returns unique codes, statuses and name suggestions. During upload it saves a new mapping when the normalized name matches exactly one Evolvus employee, that employee has no biometric code, and neither the name nor code is ambiguous within the file. Similar names, duplicate names and conflicting codes require HR review. A saved code remains authoritative on future uploads. `GET /biometric-mapping/employees?q=` searches eligible employees. `POST /biometric-mapping/confirm` accepts a reviewed list of code and employee UUID pairs plus a reason. The endpoints require `employees.manage` and an HR or Super Admin role, check conflicts, lock employee rows and commit changes atomically. A unique index protects concurrent assignments. Each assignment appends actor, time, code and reason to `biometric_mapping_history` on the existing employee row.

Run `alembic upgrade head` for revision `a6e5b1c2d3f4` before using these endpoints. No mapping table is created. The existing Evolvus employee code is never modified.

Revision `b7c8d9e0f1a2` creates `attendance_punches` and `daily_attendance` for raw punch evidence and one daily result per employee. The Excel import API is still pending. Workbook preview does not write attendance records; accepted Excel punch/time columns and calculation policy must be defined before the final import step can be enabled.
