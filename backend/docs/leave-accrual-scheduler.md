# PL accrual scheduling

The HRMS has no deployment scheduler configured. Run the leave accrual CLI from
one deployment scheduler only (for example, the host's Task Scheduler/cron, a
Kubernetes CronJob if Kubernetes already runs the service, or the organization's
existing managed scheduler). Do not start it from each API worker.

Schedule the following after the attendance finalization period closes, at a
recurring monthly cadence:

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

Each run counts distinct finalized employee work dates from the 11-month
eligibility date, credits one day per configured 20-day period, and stores the
employee, leave balance, policy, credit-period key and cutoff date in the leave
transaction ledger. Multiple API workers do not affect job count because the
job runs outside the API process.
