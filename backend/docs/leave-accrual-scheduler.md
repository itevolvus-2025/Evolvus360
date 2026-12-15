# PL accrual scheduling

The API now starts a daily PL accrual scheduler as part of its lifespan. It runs
at `LEAVE_ACCRUAL_HOUR:LEAVE_ACCRUAL_MINUTE` in
`ATTENDANCE_REMINDER_TIMEZONE` (defaults to 02:30 Asia/Kolkata). The scheduler
uses a PostgreSQL advisory lock, so only one API worker runs the accrual job
when the deployment has multiple workers or replicas. Keep `LEAVE_ACCRUAL_ENABLED=true`
in production and use PostgreSQL for this scheduler.

The standalone command remains available for manual runs or deployments that
prefer an external scheduler. Do not schedule the standalone command in
addition to the built-in scheduler unless `LEAVE_ACCRUAL_ENABLED=false`.

```powershell
Set-Location D:\EU\Evolvus360\backend
.\.venv\Scripts\python.exe -m app.jobs.leave_accrual
```

Manual execution uses the same command. A failure exits non-zero and logs a
stack trace; retry by rerunning the command after the database issue is fixed.
The job's PL transaction keys make retries idempotent. Successful and failed
runs use Python application logging (stdout/stderr); route these through the
deployment's configured log collector. The current backend logging setup emits
to stdout and does not define a local file path.

Each daily run counts distinct finalized employee work dates from the 11-month
eligibility date, credits one day per configured 20-day period, and stores the
employee, leave balance, policy, credit-period key and cutoff date in the leave
transaction ledger. Multiple API workers do not affect job count because the
PostgreSQL advisory lock elects one worker for each run.
