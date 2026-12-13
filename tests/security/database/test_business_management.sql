BEGIN;

DO $test$
DECLARE
    v_table TEXT;
    v_privilege TEXT;
    v_role TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'tenancy.organization_settings',
        'tenancy.employee_invitations',
        'tenancy.ownership_transfers',
        'operations.onboarding_requests',
        'governance.organization_events'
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
                'Missing forced RLS: %',
                v_table;
        END IF;

        FOREACH v_role IN ARRAY ARRAY[
            'perodeai_app',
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
                        'Excessive privilege: % % %',
                        v_role,
                        v_table,
                        v_privilege;
                END IF;
            END LOOP;
        END LOOP;
    END LOOP;

    RAISE NOTICE
        'PASS: Protected business management tables';


    IF has_function_privilege(
        'perodeai_app',
        'tenancy.onboard_organization(uuid,uuid,text,text,text,text,text,uuid,text,text)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_app',
        'tenancy.add_member(uuid,uuid,text,text)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Runtime can bypass customer provisioning';
    END IF;

    RAISE NOTICE
        'PASS: Original provisioning boundary preserved';


    IF NOT has_function_privilege(
        'perodeai_app',
        'tenancy.customer_onboard(uuid,uuid,uuid,jsonb,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Customer onboarding unavailable';
    END IF;

    RAISE NOTICE
        'PASS: Customer onboarding interface';


    IF has_function_privilege(
        'perodeai_app',
        'tenancy.require_customer_actor(uuid,uuid,uuid)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_app',
        'tenancy.require_customer_org_role(uuid,uuid,uuid,uuid)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Internal authorization helper exposed';
    END IF;

    RAISE NOTICE
        'PASS: Internal authorization helpers restricted';


    IF NOT EXISTS (
        SELECT 1
        FROM pg_index AS i
        JOIN pg_class AS c
            ON c.oid = i.indexrelid

        WHERE c.relname =
            'memberships_primary_owner_unique'

          AND i.indisunique
          AND i.indisvalid
          AND i.indpred IS NOT NULL
          AND i.indrelid =
              'tenancy.memberships'::regclass
    ) THEN
        RAISE EXCEPTION
            'Primary ownership constraint missing';
    END IF;

    RAISE NOTICE
        'PASS: Primary ownership uniqueness';


    IF (
        SELECT COUNT(*)
        FROM pg_trigger
        WHERE tgfoid =
            'governance.capture_organization_change()'
            ::regprocedure

          AND NOT tgisinternal
          AND tgenabled IN ('O', 'A')
    ) <> 7 THEN
        RAISE EXCEPTION
            'Organizational audit triggers incomplete';
    END IF;

    RAISE NOTICE
        'PASS: Seven organizational audit triggers';


    IF EXISTS (
        SELECT 1

        FROM tenancy.organizations AS o

        LEFT JOIN tenancy.memberships AS m
            ON m.organization_id = o.id
            AND m.role_code = 'owner'
            AND m.status = 'active'

        GROUP BY o.id

        HAVING COUNT(m.principal_id) <> 1
    ) THEN
        RAISE EXCEPTION
            'Organization lacks exactly one active owner';
    END IF;

    RAISE NOTICE
        'PASS: Existing ownership integrity';


    IF NOT tenancy.can_manage_role(
        'owner', 'admin'
    ) OR tenancy.can_manage_role(
        'admin', 'admin'
    ) OR tenancy.can_manage_role(
        'admin', 'owner'
    ) OR tenancy.can_manage_role(
        'staff', 'manager'
    ) THEN
        RAISE EXCEPTION
            'Organizational authority hierarchy weakened';
    END IF;

    RAISE NOTICE
        'PASS: Role hierarchy';

    RAISE NOTICE
        'ALL BUSINESS MANAGEMENT FOUNDATION TESTS PASSED';
END;
$test$;


-- Verify that a fabricated, nonexistent actor
-- cannot onboard an organization.

SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    BEGIN
        PERFORM tenancy.customer_onboard(
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            '{}'::JSONB,
            gen_random_uuid()
        );

        RAISE EXCEPTION
            'Unauthenticated database onboarding succeeded';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Invalid customer actor rejected';
    END;
END;
$test$;

RESET ROLE;

-- Rollback-only expiry fixtures.
-- No test identity or organization is retained.

DO $test$
DECLARE
    v_owner UUID;
    v_employee UUID;
    v_owner_version UUID;
    v_employee_version UUID;
    v_org UUID;
    v_digest TEXT := repeat('f', 64);
BEGIN
    v_owner := identity.invite_account(
        'day006-expiry-owner@example.invalid',
        NULL,
        '!expiry-test',
        repeat('a', 64)
    );

    v_employee := identity.invite_account(
        'day006-expiry-employee@example.invalid',
        NULL,
        '!expiry-test',
        repeat('b', 64)
    );

    -- Privileged test fixture setup only.

    UPDATE identity.auth_users

    SET is_active = TRUE,
        email_verified_at = NOW()

    WHERE principal_id IN (
        v_owner,
        v_employee
    );

    SELECT session_version
    INTO v_owner_version
    FROM identity.auth_users
    WHERE principal_id = v_owner;

    SELECT session_version
    INTO v_employee_version
    FROM identity.auth_users
    WHERE principal_id = v_employee;

    v_org := (
        tenancy.customer_onboard(
            v_owner,
            v_owner_version,
            gen_random_uuid(),
            jsonb_build_object(
                'slug',
                'expiry-test-' || gen_random_uuid()::TEXT,

                'display_name', 'Expiry Test',
                'business_type', 'retail',
                'base_currency', 'TZS',
                'timezone', 'Africa/Dar_es_Salaam',
                'branch_name', 'Main Branch'
            ),
            gen_random_uuid()
        ) ->> 'organization_id'
    )::UUID;

    PERFORM tenancy.customer_invite(
        v_owner,
        v_owner_version,
        v_org,

        jsonb_build_object(
            'email',
            'day006-expiry-employee@example.invalid',

            'role_code', 'staff',
            'branch_scope', 'all',
            'branch_ids', '[]'::JSONB
        ),

        v_digest,
        repeat('c', 64),
        '!expiry-test',
        gen_random_uuid()
    );

    UPDATE tenancy.employee_invitations

    SET created_at = NOW() - INTERVAL '4 days',
        expires_at = NOW() - INTERVAL '1 day'

    WHERE token_digest = v_digest;

    BEGIN
        PERFORM tenancy.customer_accept_invitation(
            v_employee,
            v_employee_version,
            v_digest,
            gen_random_uuid()
        );

        RAISE EXCEPTION
            'Expired membership invitation accepted';

    EXCEPTION
        WHEN invalid_parameter_value THEN
            RAISE NOTICE
                'PASS: Expired membership invitation denied';
    END;

    IF EXISTS (
        SELECT 1
        FROM tenancy.memberships
        WHERE organization_id = v_org
          AND principal_id = v_employee
    ) THEN
        RAISE EXCEPTION
            'Expired invitation created membership';
    END IF;

    RAISE NOTICE
        'PASS: Expired invitation leaves no membership';
END;
$test$;


ROLLBACK;
