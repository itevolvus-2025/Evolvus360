"""backfill daily attendance rows for already approved leave requests"""

from alembic import op


revision = "d9e0f1a2b3c4"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        WITH approved_leave_days AS (
            SELECT DISTINCT ON (lr.employee_id, day_value::date)
                lr.id AS request_id,
                lr.employee_id,
                day_value::date AS work_date,
                lr.leave_type,
                lr.half_day
            FROM leave_requests AS lr
            JOIN leave_policies AS lp ON lp.id = lr.policy_id
            CROSS JOIN LATERAL generate_series(
                lr.from_date,
                lr.to_date,
                interval '1 day'
            ) AS day_value
            WHERE lr.status = 'APPROVED'
              AND NOT (
                  COALESCE((lp.settings->'weekly_off_days')::jsonb, '["SUNDAY"]'::jsonb)
                  ? (ARRAY[
                      'MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY',
                      'FRIDAY', 'SATURDAY', 'SUNDAY'
                  ])[EXTRACT(ISODOW FROM day_value)::integer]
              )
            ORDER BY lr.employee_id, day_value::date, lr.id
        )
        INSERT INTO daily_attendance (
            employee_id,
            work_date,
            worked_minutes,
            status,
            source,
            manual_override,
            adjustment_history,
            remarks
        )
        SELECT
            employee_id,
            work_date,
            CASE WHEN half_day THEN 240 ELSE 0 END,
            'on_leave',
            'manual',
            TRUE,
            jsonb_build_array(jsonb_build_object(
                'kind', 'approved_leave',
                'request_id', request_id::text,
                'source', 'migration_backfill'
            )),
            'Approved ' || leave_type || ' leave'
        FROM approved_leave_days
        ON CONFLICT (employee_id, work_date) DO UPDATE
        SET worked_minutes = CASE
                WHEN EXCLUDED.worked_minutes = 240
                    THEN LEAST(daily_attendance.worked_minutes, 240)
                ELSE 0
            END,
            status = 'on_leave',
            source = 'manual',
            manual_override = TRUE,
            adjustment_history = COALESCE(daily_attendance.adjustment_history::jsonb, '[]'::jsonb)
                || EXCLUDED.adjustment_history::jsonb,
            remarks = EXCLUDED.remarks
        WHERE daily_attendance.finalized_at IS NULL
          AND daily_attendance.manual_override IS FALSE
        """
    )


def downgrade() -> None:
    # The backfill may update pre-existing unfinalized rows, so deleting those
    # rows on downgrade could destroy attendance evidence. Keep the data.
    pass
