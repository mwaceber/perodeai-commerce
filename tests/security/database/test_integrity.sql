BEGIN;

DO $test$
DECLARE
    v_table TEXT;
    v_role TEXT;
    v_privilege TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'commerce_sales.reservation_bindings',
        'commerce_inventory.operation_reversals',
        'operations.commercial_outbox',
        'operations.commercial_event_receipts',
        'operations.commercial_event_counts',
        'operations.outbox_requeues',
        'operations.worker_activity'
    ]
    LOOP

        IF NOT EXISTS (
            SELECT 1
            FROM pg_class
            WHERE oid = to_regclass(v_table)
              AND relrowsecurity
              AND relforcerowsecurity
        ) THEN
            RAISE EXCEPTION
                'Integrity RLS missing: %', v_table;
        END IF;

        FOREACH v_role IN ARRAY ARRAY[
            'perodeai_app',
            'perodeai_worker',
            'perodeai_tenant_operator'
        ]
        LOOP

            FOREACH v_privilege IN ARRAY ARRAY[
                'SELECT',
                'INSERT',
                'UPDATE',
                'DELETE',
                'TRUNCATE'
            ]
            LOOP

                IF has_table_privilege(
                    v_role,
                    v_table,
                    v_privilege
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe integrity table access: %',
                        v_table;
                END IF;

            END LOOP;

        END LOOP;

    END LOOP;

    RAISE NOTICE 'PASS: Integrity tables protected';


    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'perodeai_worker'

        AND (
            rolsuper
            OR rolcreatedb
            OR rolcreaterole
            OR rolreplication
            OR rolbypassrls
            OR rolinherit
        )
    ) OR pg_has_role(
        'perodeai_worker',
        'perodeai_owner',
        'MEMBER'
    ) THEN
        RAISE EXCEPTION 'Unsafe worker role';
    END IF;

    RAISE NOTICE 'PASS: Worker role restricted';


    IF NOT has_function_privilege(
        'perodeai_worker',
        'operations.process_outbox_one()',
        'EXECUTE'
    ) OR NOT has_function_privilege(
        'perodeai_worker',
        'operations.expire_reservation_one()',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Worker functions unavailable';
    END IF;

    IF has_function_privilege(
        'perodeai_app',
        'operations.process_outbox_one()',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_app',
        'operations.expire_reservation_one()',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_worker',
        'operations.requeue_dead_event(uuid,text)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_app',
        'operations.requeue_dead_event(uuid,text)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Background function privilege escalation';
    END IF;

    RAISE NOTICE 'PASS: Worker interfaces restricted';


    IF has_function_privilege(
        'perodeai_worker',
        'commerce_sales.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_worker',
        'commerce_inventory.post_movement(uuid,uuid,uuid,uuid,text,numeric,numeric,numeric)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_worker',
        'commerce_inventory.reverse_operation(uuid,uuid,uuid,uuid,uuid,text,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Worker has general commercial authority';
    END IF;

    RAISE NOTICE 'PASS: Worker cannot conduct sales';


    IF NOT EXISTS (
        SELECT 1
        FROM identity.principals
        WHERE id =
            '00000000-0000-4000-8000-000000000010'
        AND status = 'disabled'
    ) OR EXISTS (
        SELECT 1
        FROM tenancy.memberships
        WHERE principal_id =
            '00000000-0000-4000-8000-000000000010'
    ) THEN
        RAISE EXCEPTION
            'Invalid automated maintenance identity';
    END IF;

    RAISE NOTICE 'PASS: System principal is noninteractive';


    IF EXISTS (
        SELECT 1
        FROM operations.all_integrity_findings
    ) THEN
        RAISE EXCEPTION
            'Commercial integrity discrepancies detected';
    END IF;

    RAISE NOTICE 'PASS: Cross-domain integrity';

END;
$test$;


SET LOCAL ROLE perodeai_worker;

DO $test$
BEGIN
    BEGIN

        PERFORM 1
        FROM commerce_sales.payment_entries;

        RAISE EXCEPTION
            'Worker obtained direct payment access';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Direct payment access denied';
    END;

    BEGIN

        PERFORM operations.requeue_dead_event(
            gen_random_uuid(),
            'Unauthorized recovery'
        );

        RAISE EXCEPTION
            'Worker obtained recovery authority';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Unauthorized recovery denied';
    END;
END;
$test$;

RESET ROLE;

ROLLBACK;