BEGIN;

DO $test$
DECLARE
    table_name TEXT;
    privilege_name TEXT;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
        'identity.auth_users',
        'identity.auth_tokens',
        'identity.auth_factors',
        'governance.factor_events',
        'identity.auth_rate_windows',
        'governance.auth_events'
    ]
    LOOP
        FOREACH privilege_name IN ARRAY ARRAY[
            'SELECT',
            'INSERT',
            'UPDATE',
            'DELETE',
            'TRUNCATE'
        ]
        LOOP
            IF has_table_privilege(
                'perodeai_app',
                table_name,
                privilege_name
            ) OR has_table_privilege(
                'perodeai_tenant_operator',
                table_name,
                privilege_name
            ) THEN
                RAISE EXCEPTION
                    'Excessive authentication access: % %',
                    table_name,
                    privilege_name;
            END IF;
        END LOOP;
    END LOOP;

    RAISE NOTICE
        'PASS: Authentication table privileges';


    IF NOT EXISTS (
        SELECT 1
        FROM pg_class
        WHERE oid = 'identity.auth_users'::regclass
          AND relrowsecurity
          AND relforcerowsecurity
    ) THEN
        RAISE EXCEPTION
            'Authentication table lacks forced RLS';
    END IF;

    FOREACH table_name IN ARRAY ARRAY['identity.auth_factors','governance.factor_events']
    LOOP
        IF NOT EXISTS (SELECT FROM pg_class WHERE oid=table_name::regclass
            AND relrowsecurity AND relforcerowsecurity)
           OR has_table_privilege('perodeai_worker',table_name,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
        THEN RAISE EXCEPTION 'Factor storage privilege failure'; END IF;
    END LOOP;
    FOREACH privilege_name IN ARRAY ARRAY[
        'identity.factor_state(uuid,uuid)',
        'identity.factor_commit(uuid,uuid,uuid,bigint,text,text,text[],boolean)',
        'identity.upgrade_password_hash(uuid,uuid,text,text)'
    ] LOOP
        IF has_function_privilege('perodeai_worker',privilege_name,'EXECUTE')
           OR has_function_privilege('perodeai_tenant_operator',privilege_name,'EXECUTE')
           OR NOT has_function_privilege('perodeai_app',privilege_name,'EXECUTE')
        THEN RAISE EXCEPTION 'Unexpected authentication operation grant'; END IF;
    END LOOP;

    RAISE NOTICE
        'PASS: Authentication table RLS';


    IF has_function_privilege(
        'perodeai_app',
        'identity.invite_account(text,uuid,text,text)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Runtime can invite arbitrary accounts';
    END IF;

    RAISE NOTICE
        'PASS: Invitation authority separation';


    IF has_function_privilege(
        'perodeai_app',
        'identity.set_account_enabled(uuid,boolean)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Runtime can enable or disable accounts';
    END IF;

    RAISE NOTICE
        'PASS: Account lifecycle authority separation';


    IF NOT has_function_privilege(
        'perodeai_app',
        'identity.auth_lookup(text,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Runtime credential lookup unavailable';
    END IF;

    IF has_function_privilege(
        'perodeai_tenant_operator',
        'identity.auth_lookup(text,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Operator can retrieve credential hashes';
    END IF;

    RAISE NOTICE
        'PASS: Authentication lookup restrictions';


    IF EXISTS (
        SELECT 1
        FROM pg_proc AS p

        JOIN pg_namespace AS n
            ON n.oid = p.pronamespace

        CROSS JOIN LATERAL aclexplode(
            COALESCE(
                p.proacl,
                acldefault('f', p.proowner)
            )
        ) AS acl

        WHERE n.nspname IN (
            'identity',
            'tenancy',
            'governance'
        )

          AND p.prosecdef
          AND acl.grantee = 0
          AND acl.privilege_type = 'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'PUBLIC can execute privileged functions';
    END IF;

    RAISE NOTICE
        'PASS: No PUBLIC privileged function execution';


    IF NOT has_table_privilege(
        'perodeai_app',
        'platform.django_session',
        'INSERT'
    ) OR has_table_privilege(
        'perodeai_app',
        'platform.django_session',
        'TRUNCATE'
    ) THEN
        RAISE EXCEPTION
            'Unsafe session table permissions';
    END IF;

    RAISE NOTICE
        'PASS: Restricted session table permissions';

    RAISE NOTICE
        'ALL AUTHENTICATION FOUNDATION TESTS PASSED';
END;
$test$;

ROLLBACK;
