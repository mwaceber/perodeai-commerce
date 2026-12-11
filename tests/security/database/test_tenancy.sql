-- PerodeAI Commerce
-- Day003: Tenancy security and integration tests.

BEGIN;

DO $test$
BEGIN
    IF (
        SELECT COUNT (*) FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace

        WHERE (n.nspname, c.relname) IN (
            ('identity', 'principals'),
            ('tenancy', 'organizations'),
            ('tenancy', 'memberships'),
            ('tenancy', 'branches'),
            ('tenancy', 'branch_assignments')
        )
        AND c.relrowsecurity AND c.relforcerowsecurity
    ) <> 5 THEN RAISE EXCEPTION 'FAIL: Missing forced RLS configuration.';
    END IF;

    RAISE NOTICE 'PASS: Forced RLS on protected tables.';

    IF NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = 'perodeai_tenant_operator' AND rolcanlogin
        AND NOT rolsuper AND NOT rolcreatedb
        AND NOT rolcreaterole AND NOT rolreplication
        AND NOT rolbypassrls
    ) THEN RAISE EXCEPTION 'FAIL: Unsafe tenant operator attributes';
    END IF;

    IF pg_has_role (
        'perodeai_tenant_operator', 'perodeai_owner', 'MEMBER'
    ) THEN RAISE EXCEPTION 'FAIL: Operator has owner membership.';
    END IF;

    IF has_table_privilege (
        'perodeai_tenant_operator', 'tenancy.organizations', 'SELECT'
    ) OR has_table_privilege (
        'perodeai_tenant_operator', 'tenancy.memberships', 'INSERT'
    ) THEN RAISE EXCEPTION 'FAIL: Operator has direct table access.';
    END IF;

    RAISE NOTICE 'PASS: Tenant operator restrictions.';

    IF has_table_privilege (
        'perodeai_app', 'tenancy.memberships', 'INSERT'
    ) OR has_table_privilege (
        'perodeai_app', 'tenancy.memberships', 'UPDATE'
    ) THEN RAISE EXCEPTION 'FAIL: Runtime can modify memberships.';
    END IF;

    IF has_function_privilege (
        'perodeai_app', 'identity.register_principal(uuid)', 'EXECUTE'
    ) THEN RAISE EXCEPTION 'FAIL: Runtime can register principals.';
    END IF;

    IF has_column_privilege (
        'perodeai_app', 'tenancy.branches', 'organization_id', 'UPDATE'
    ) THEN RAISE EXCEPTION 'FAIL: Runtime can change branch ownership.';
    END IF;

    RAISE NOTICE 'PASS: Runtime privilege restriction.';
END;
$test$;

SET LOCAL ROLE perodeai_tenant_operator;

SELECT identity.register_principal('10000000-0000-4000-8000-000000000001');
SELECT identity.register_principal('10000000-0000-4000-8000-000000000002');
SELECT identity.register_principal('10000000-0000-4000-8000-000000000003');
SELECT identity.register_principal('10000000-0000-4000-8000-000000000004');

SELECT tenancy.onboard_organization(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000001',
    'day003-alpha',
    'Alpha Organization',
    'retail',
    'TZS',
    'Africa/Dar_es_Salaam',
    '30000000-0000-4000-8000-000000000001',
    'Alpha Main'
);

SELECT tenancy.onboard_organization(
    '20000000-0000-4000-8000-000000000002',
    '10000000-0000-4000-8000-000000000002',
    'day003-beta',
    'Beta Organization',
    'retail',
    'TZS',
    'Africa/Dar_es_Salaam',
    '30000000-0000-4000-8000-000000000002',
    'Beta Main'
);

SELECT tenancy.add_member(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000003',
    'manager',
    'assigned'
);

SELECT tenancy.assign_branch(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000003',
    '30000000-0000-4000-8000-000000000001'
);

SELECT tenancy.add_member(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000004',
    'staff',
    'assigned'
);

SELECT tenancy.add_member(
    '20000000-0000-4000-8000-000000000002',
    '10000000-0000-4000-8000-000000000003',
    'staff',
    'all'
);

RESET ROLE;

SET LOCAL ROLE perodeai_app;

DO $test$
DECLARE
    org_a CONSTANT UUID := '20000000-0000-4000-8000-000000000001';

    org_b CONSTANT UUID := '20000000-0000-4000-8000-000000000002';

    owner_a CONSTANT UUID := '10000000-0000-4000-8000-000000000001';

    manager_a CONSTANT UUID := '10000000-0000-4000-8000-000000000003';

    staff_a CONSTANT UUID := '10000000-0000-4000-8000-000000000004';

    branch_a CONSTANT UUID := '30000000-0000-4000-8000-000000000001';

    branch_b CONSTANT UUID := '30000000-0000-4000-8000-000000000002';

    second_branch UUID;

    affected_rows INTEGER;
BEGIN
    -- TEST: No tenant context means no data.

    IF EXISTS (SELECT 1 FROM tenancy.organizations) 
        OR EXISTS (SELECT 1 FROM tenancy.branches)
        OR EXISTS (SELECT 1 FROM tenancy.memberships)
    THEN RAISE EXCEPTION 'FAIL: Tenant data visible without context.';
    END IF;

    RAISE NOTICE 'PASS: Default-deny tenant access.';

    -- TEST: Unauthorized tenant context.
    BEGIN
        PERFORM tenancy.set_context(owner_a, org_b);
        RAISE EXCEPTION 'FAIL: Unauthorized context accepted.';

    EXCEPTION WHEN insufficient_privilege THEN RAISE NOTICE
        'PASS: Unauthorized context rejected.';
    END;

    -- Etablish organization Alpha context.

    PERFORM tenancy.set_context(owner_a, org_a);

    -- TEST: Cross-tenant organization visibility.

    IF (SELECT COUNT (*) FROM tenancy.organizations ) <> 1
    THEN RAISE EXCEPTION 'FAIL: Incorrect organization visibility.';
    END IF;

    IF EXISTS (
        SELECT 1 FROM tenancy.organizations WHERE id = org_b
    ) THEN RAISE EXCEPTION 'FAIL: Cross-tenant organization access.';
    END IF;

    RAISE NOTICE 'PASS: Organization isolation.';


    -- TEST: Cross-tenant membership visibility.

    IF EXISTS (
        SELECT 1 FROM tenancy.memberships WHERE organization_id = org_b
    ) OR (SELECT COUNT (*) FROM tenancy.memberships) <> 3
    THEN RAISE EXCEPTION 'FAIL: Membership isolation';
    END IF;

    RAISE NOTICE 'PASS: Membership isolation.';

    -- TEST: Authorized owner branch creation.
    INSERT INTO tenancy.branches (
        organization_id, code, name
    )
    VALUES (
        org_a, 'SECOND', 'Alpha Second Branch'
    ) RETURNING id INTO second_branch;

    RAISE NOTICE 'PASS: Authorized branch creation.';

    -- TEST: Cross-tenant branch creation.
    BEGIN
        INSERT INTO tenancy.branches (
            organization_id, code, name
        )
        VALUES (org_b, 'INVALID', 'Unauthorized branch');
        RAISE EXCEPTION 'FAIL: Cross-tenant branch created.';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: Cross-tenant insertion rejected.';
    END;


    -- TEST: Cross-tenant branch modification.
    UPDATE tenancy.branches SET name = 'Unauthorized Modification'
    WHERE id = branch_b;

    GET DIAGNOSTICS affected_rows = ROW_COUNT;

    IF affected_rows <> 0 THEN RAISE EXCEPTION 'FAIL: Cross-tenant branch modified.';
    END IF;

    RAISE NOTICE 'PASS: Cross-tenant update blocked.';

    -- TEST: Unauthorized tenant reassignment

    BEGIN
        UPDATE tenancy.branches SET organization_id = org_b
        WHERE id = branch_a;
        RAISE EXCEPTION 'FAIL: Branch ownership changed.';

    EXCEPTION WHEN insufficient_privilege THEN 
        RAISE NOTICE 'PASS: Branch ownership immutable to runtime.';
    END;

    -- TEST: Unauthorized membership escalation.

    BEGIN
        UPDATE tenancy.memberships SET role_code = 'owner'
        WHERE principal_id = manager_a;
        RAISE EXCEPTION 'FAIL: Runtime escalated mebership.';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: Membership escalation rejected,';
    END;

    -- TEST: Unauthorized provisioning function

    BEGIN
        PERFORM tenancy.add_member(
            org_a, owner_a, 'admin', 'all'
        );
        RAISE EXCEPTION 'FAIL: Runtime accessed provisioning inetrface';
    
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: Provisioning interface restricted';
    END;

    -- Establish assigned manager context

    PERFORM tenancy.set_context(manager_a, org_a);

    -- TEST: Assigned branch visibility

    IF (
        SELECT COUNT(*) FROM tenancy.branches
    ) <> 1 OR NOT EXISTS (
        SELECT 1 FROM tenancy.branches WHERE id = branch_a
    ) THEN RAISE EXCEPTION 'FAIL: Branch visibility restriction.';
    END IF;

    IF EXISTS (
        SELECT 1 FROM tenancy.branches WHERE id = second_branch
    ) THEN RAISE EXCEPTION 'FAIL: UNassigned branch visible';
    END IF;

    RAISE NOTICE 'PASS: Assigned branch visibility';

    -- TEST: Ordinary members see their own memberships

    IF (
        SELECT COUNT(*) FROM tenancy.memberships 
    ) <> 1 THEN RAISE EXCEPTION 'FAIL: Restricted mebership visibilty';
    END IF;

    RAISE NOTICE 'PASS: Membership visibility by role.';

    -- TEST: Assigned manager can modify own branch

    UPDATE tenancy.branches SET name = 'Alpha Main Updated' WHERE id = branch_a;
    GET DIAGNOSTICS affected_rows = ROW_COUNT;

    IF affected_rows <> 1 THEN RAISE EXCEPTION 'FAIL: Authorized manager update rejected.';
    END IF;

    RAISE NOTICE 'PASS: Authorized manager update';

    -- TEST: Manager cannot modify unassigned branches

    UPDATE tenancy.branches SET name = 'Unauthorized manager update' WHERE id = second_branch;
    GET DIAGNOSTICS affected_rows = ROW_COUNT;

    IF affected_rows <> 0 THEN RAISE EXCEPTION 'FAIL: Unassigned branch modified';
    END IF;

    RAISE NOTICE 'PASS: Unassigned branch modification blocked';


    -- TEST: Manager cannot create branches

    BEGIN 
        INSERT INTO tenancy.branches (
            organization_id, code, name
        )
        VALUES (
            org_a, 'MANAGER', 'Unauthorized Manager Branch'
        );
        RAISE EXCEPTION 'FAIL: Manager created branch';
    
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: Manager branch creation denied.';
    END;

    -- Same identity, different organization

    PERFORM tenancy.set_context(manager_a, org_b);
    IF NOT EXISTS (
        SELECT 1 FROM tenancy.branches WHERE id = branch_b
    ) OR EXISTS (
        SELECT 1 FROM tenancy.branches WHERE id = branch_a
    ) THEN RAISE EXCEPTION 'FAIL: Manager authority leaked into staff role';
    END IF;

    UPDATE tenancy.branches SET name = 'Unauthorized Staff Update' WHERE id = branch_b;
    GET DIAGNOSTICS affected_rows = ROW_COUNT;

    IF affected_rows <> 0 THEN RAISE EXCEPTION 'FAIL: Staff modified branch';
    END IF;

    RAISE NOTICE 'PASS: Independent roles across organizations.';

    -- TEST: Assigned scope without assignments

    PERFORM tenancy.set_context(staff_a, org_a);

    IF EXISTS (
        SELECT 1 FROM tenancy.branches
    ) THEN RAISE EXCEPTION 'FAIL: Unassigned employee can read branches';
    END IF;

    RAISE NOTICE 'PASS: Empty branch scope denies access.';

    --- TEST: Raw setting cannot create membership where no valid mebership exists

    PERFORM set_config (
        'perodeai.principal_id', owner_a::TEXT, TRUE
    );

    PERFORM set_config (
        'perodeai.organization_id', org_b::TEXT, TRUE
    );

    IF EXISTS (SELECT 1 FROM tenancy.organizations) OR EXISTS (
        SELECT 1 FROM tenancy.branches
    ) THEN RAISE EXCEPTION 'FAIL: Invalid mebership context leaked data.';
    END IF;

    RAISE NOTICE 'PASS: Membership revalidated by RLS';

    -- Retain the manager context for the subsequent membership revocation tests

    PERFORM tenancy.set_context(manager_a, org_a);

END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_owner;

DO $test$
BEGIN
    -- Attemp a cross-tenant relationship even under privileged object ownership

    BEGIN
        INSERT INTO tenancy.branch_assignments (
            organization_id, principal_id, branch_id
        )
        VALUES (
            '20000000-0000-4000-8000-000000000001',
            '10000000-0000-4000-8000-000000000003',
            '30000000-0000-4000-8000-000000000002'
        );
        RAISE EXCEPTION 'FAIL: Cross-tenant foreign key accepted';

    EXCEPTION WHEN foreign_key_violation THEN
        RAISE NOTICE 'PASS: Cross-tenant relational integrity';
    END;
END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_tenant_operator;

DO $test$
BEGIN
    BEGIN
        -- The branch UUID already belongs to Alpha.
        -- This must cause the entire onboarding function to fail

        PERFORM tenancy.onboard_organization(
            '20000000-0000-4000-8000-000000000003',
            '10000000-0000-4000-8000-000000000001',
            'day003-test-failed',
            'Failed Organization',
            'retail',
            'TZS',
            'Africa/Dar_es_Salaam',
            '30000000-0000-4000-8000-000000000001',
            'Duplicate Branch'
        );
        RAISE EXCEPTION 'FAIL: Invalid onboarding succeded.';
    
    EXCEPTION WHEN unique_violation THEN
        RAISE NOTICE 'PASS: Invalid onboarding rejected.';
    END;
END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_owner;

DO $test$
BEGIN
    IF EXISTS (
        SELECT 1 FROM tenancy.organizations
        WHERE slug = 'day003-test-failed'
    ) THEN RAISE EXCEPTION 'FAIL: Partial organization remained.';
    END IF;

    RAISE NOTICE 'PASS: Atomic organization provisioning';

END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_tenant_operator;

SELECT tenancy.set_membership_status(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000003',
    'revoked'
);

RESET ROLE;

SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    -- THe earlie Alpha context is still set but membership is no longer active.

    IF EXISTS (SELECT 1 FROM tenancy.branches)
    OR EXISTS (SELECT 1 FROM tenancy.organizations)
    THEN RAISE EXCEPTION 'FAIL: Revoked mebership retained access.';
    END IF;

    BEGIN
        PERFORM tenancy.set_context(
            '10000000-0000-4000-8000-000000000003',
            '20000000-0000-4000-8000-000000000001'
        );
        RAISE EXCEPTION 'FAIL: Revoked membership established context';
    EXCEPTION WHEN insufficient_privilege THEN
        RAISE NOTICE 'PASS: REvoked membership denied.';
    END;

    -- Its independent Beta membership remained active

    PERFORM tenancy.set_context(
        '10000000-0000-4000-8000-000000000003',
        '20000000-0000-4000-8000-000000000002'
    );
    IF NOT EXISTS (SELECT 1 FROM tenancy.branches)
        THEN RAISE EXCEPTION 'FAIL: Independent membership affected';
    END IF;

    RAISE NOTICE 'PASS: Tenant-specific membership revocation.';
END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_tenant_operator;

SELECT tenancy.set_membership_status(
    '20000000-0000-4000-8000-000000000001',
    '10000000-0000-4000-8000-000000000003',
    'active'
);
RESET ROLE;

SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    PERFORM tenancy.set_context(
        '10000000-0000-4000-8000-000000000003',
        '20000000-0000-4000-8000-000000000001'
    );

    IF EXISTS (SELECT 1 FROM tenancy.branches) THEN
        RAISE EXCEPTION 'FAIL: Previous assignments restored automatically.';
    END IF;

    RAISE NOTICE 'PASS: Reactivation doesnot restore brancg grants';
END;
$test$;

RESET ROLE;

SET LOCAL ROLE perodeai_tenant_operator;

DO $test$
BEGIN
    BEGIN
        PERFORM tenancy.set_membership_status(
            '20000000-0000-4000-8000-000000000001',
            '10000000-0000-4000-8000-000000000001',
            'revoked'
        );
        RAISE EXCEPTION 'FAIL; Primary owner revoked';
    
    EXCEPTION WHEN invalid_parameter_value THEN
        RAISE NOTICE 'PASS: Primary owner membership protected.';
    END;
END;
$test$;


SELECT tenancy.set_organization_status(
    '20000000-0000-4000-8000-000000000001',
    'suspended'
);
RESET ROLE;

SET LOCAL ROLE perodeai_app;
DO $test$
BEGIN
    IF EXISTS (SELECT 1 FROM tenancy.organizations)
    THEN RAISE EXCEPTION 'FAIL: Suspended tenant retains access.';
    END IF;

    BEGIN 
        PERFORM tenancy.set_context(
            '10000000-0000-4000-8000-000000000001',
            '20000000-0000-4000-8000-000000000001'
        );
        RAISE EXCEPTION 'FAIL: Suspended tenant established context';
    EXCEPTION WHEN insufficient_privilege THEN 
        RAISE NOTICE 'PASS: Suspended organization denied';
    END;
END;
$test$;

RESET ROLE;

-- Remove all fixtures and modifications

ROLLBACK;

BEGIN;

SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    IF tenancy.current_organization_id() IS NOT NULL
        OR tenancy.current_principal_id() IS NOT NULL
    THEN RAISE EXCEPTION 'FAIL: Tenant context survived rollback';
    END IF;

    RAISE NOTICE 'PASS: Context cleared after rollback';
END;
$test$;


-- Establish local setting solely to verify their lifetime across a successful commit.

SELECT set_config (
    'perodeai.organization_id',
    '20000000-0000-4000-8000-000000000001',
    TRUE
);

SELECT set_config (
    'perodeai.principal_id',
    '10000000-0000-4000-8000-000000000001',
    TRUE
);

COMMIT;


BEGIN;

SET LOCAL ROLE  perodeai_app;

DO $test$
BEGIN
    IF tenancy.current_organization_id() IS NOT NULL 
        OR tenancy.current_principal_id() IS NOT NULL
    THEN RAISE EXCEPTION 'FAIL: Tenant context survived commit';
    END IF;

    RAISE NOTICE 'PASS: Context cleared after commit';

    IF EXISTS (
        SELECT 1 FROM tenancy.organizations
    ) THEN RAISE EXCEPTION 'FAIL: Data visible without context';
    END IF;

    RAISE NOTICE 'ALL TENANCY SECURITY TESTS PASSED';
END;
$test$;

ROLLBACK;