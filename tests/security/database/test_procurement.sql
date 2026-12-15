BEGIN;

DO $test$
DECLARE
    v_table RECORD;
    v_role TEXT;
    v_privilege TEXT;
BEGIN

    IF (
        SELECT COUNT(*)

        FROM pg_class AS c

        JOIN pg_namespace AS n
          ON n.oid = c.relnamespace

        WHERE n.nspname = 'commerce_procurement'
          AND c.relkind = 'r'
    ) <> 12 THEN
        RAISE EXCEPTION 'Incorrect procurement table count';
    END IF;


    FOR v_table IN

        SELECT c.oid, c.relname,
               c.relrowsecurity,
               c.relforcerowsecurity

        FROM pg_class AS c

        JOIN pg_namespace AS n
          ON n.oid = c.relnamespace

        WHERE n.nspname = 'commerce_procurement'
          AND c.relkind = 'r'

    LOOP

        IF NOT v_table.relrowsecurity
           OR NOT v_table.relforcerowsecurity
        THEN
            RAISE EXCEPTION
                'Missing procurement RLS: %',
                v_table.relname;
        END IF;


        FOREACH v_role IN ARRAY ARRAY[
            'perodeai_app',
            'perodeai_worker',
            'perodeai_tenant_operator'
        ]
        LOOP

            FOREACH v_privilege IN ARRAY ARRAY[
                'SELECT', 'INSERT', 'UPDATE',
                'DELETE', 'TRUNCATE'
            ]
            LOOP

                IF has_table_privilege(
                    v_role, v_table.oid, v_privilege
                ) THEN
                    RAISE EXCEPTION
                        'Unsafe procurement privilege: % % %',
                        v_role,
                        v_table.relname,
                        v_privilege;
                END IF;

            END LOOP;

        END LOOP;

    END LOOP;

    RAISE NOTICE 'PASS: All procurement tables protected';


    IF (
        SELECT COUNT(*)
        FROM tenancy.role_permissions
        WHERE permission_code LIKE 'procurement.%'
    ) <> 32 THEN
        RAISE EXCEPTION 'Incorrect procurement permissions';
    END IF;


    IF (
        SELECT COUNT(*)

        FROM pg_proc AS p

        JOIN pg_namespace AS n
          ON n.oid = p.pronamespace

        WHERE n.nspname = 'commerce_procurement'

          AND has_function_privilege(
              'perodeai_app', p.oid, 'EXECUTE'
          )
    ) <> 2 THEN
        RAISE EXCEPTION
            'Incorrect procurement execution boundary';
    END IF;


    IF EXISTS (
        SELECT 1

        FROM pg_proc AS p

        JOIN pg_namespace AS n
          ON n.oid = p.pronamespace

        WHERE n.nspname = 'commerce_procurement'

          AND (
              has_function_privilege(
                  'perodeai_worker', p.oid, 'EXECUTE'
              )

              OR has_function_privilege(
                  'perodeai_tenant_operator',
                  p.oid, 'EXECUTE'
              )
          )
    ) THEN
        RAISE EXCEPTION
            'Unauthorized procurement execution';
    END IF;


    IF has_table_privilege(
        'perodeai_app',
        'commerce_procurement.invoice_position',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Confidential invoice view exposed';
    END IF;

    RAISE NOTICE 'PASS: Procurement execution restricted';


    IF EXISTS (
        SELECT 1
        FROM operations.all_integrity_findings
    ) THEN
        RAISE EXCEPTION 'Commercial integrity failure';
    END IF;

    RAISE NOTICE 'PASS: Procurement reconciliation';

END;
$test$;


SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN

    BEGIN

        PERFORM commerce_procurement.customer_command(
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            'order.create',
            '{}'::JSONB,
            gen_random_uuid()
        );

        RAISE EXCEPTION 'Invalid procurement actor accepted';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE 'PASS: Invalid actor rejected';
    END;

END;
$test$;

RESET ROLE;

ROLLBACK;