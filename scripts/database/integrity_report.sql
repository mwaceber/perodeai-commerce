\set ON_ERROR_STOP on

BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

\echo 'Commercial operational metrics'

SELECT *
FROM operations.commercial_operational_metrics;

\echo 'Background worker activity'

SELECT
    task_name,
    successful_units,
    last_poll_at,
    last_success_at,

    EXTRACT(
        EPOCH FROM (
            clock_timestamp() - last_poll_at
        )
    ) AS heartbeat_age_seconds

FROM operations.worker_activity

ORDER BY task_name;

\echo 'Integrity findings by category'

SELECT
    issue_code,
    COUNT(*) AS findings

FROM operations.all_integrity_findings

GROUP BY issue_code
ORDER BY findings DESC, issue_code;

\echo 'Detailed integrity findings'

SELECT *
FROM operations.all_integrity_findings

ORDER BY issue_code, organization_id

LIMIT 100;

\echo 'Dead-letter events'

SELECT
    id,
    organization_id,
    source_domain,
    event_type,
    attempts,
    last_error_state,
    occurred_at

FROM operations.commercial_outbox

WHERE status = 'dead'

ORDER BY occurred_at

LIMIT 100;

DO $block$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM operations.all_integrity_findings
    ) THEN
        RAISE EXCEPTION
            'Commercial integrity investigation required';
    END IF;
END;
$block$;

COMMIT;