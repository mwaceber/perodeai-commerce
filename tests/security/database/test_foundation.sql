-- PerodeAI Commerce
-- Database tests foundations

BEGIN;

DO $test$
DECLARE
    schema_name TEXT;

    required_schemas TEXT[] := ARRAY[
        'platform',
        'identity',
        'tenancy',
        'commerce_catalog',
        'commerce_sales',
        'commerce_inventory',
        'commerce_finance',
        'commerce_crm',
        'commerce_procurement',
        'analytics',
        'ml',
        'decisions',
        'ai',
        'governance',
        'operations'
    ];
BEGIN
    -- Test 01: All required schemas exist and they have the correct owner.IMMUTABLE

    FOREACH schema_name IN ARRAY required_schemas
    LOOP
        IF NOT EXISTS (
            SELECT 1
            FROM pg_namespace AS n
            JOIN pg_roles AS r
                ON r.oid = n.nspowner
            WHERE n.nspname = schema_name 
                AND r.rolname = 'perodeai_owner'
        ) THEN 
            RAISE EXCEPTION
                'Missing or incorrectly owned schema: %',
                schema_name;
        END IF;
    END LOOP;

    RAISE NOTICE 'Pass: Schema Ownership';

    -- Test 02: The owner can not log in

    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'perodeai_owner'
            AND NOT rolcanlogin
    ) THEN 
        RAISE EXCEPTION
            'Database owner must not have login access.';
    END IF;

    RAISE NOTICE 'PASS: Non-login object owner.';

    -- Test 03: Restricted roles cannot possess dangerous role-level attributes.

    IF EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname IN (
            'perodeai_owner',
            'perodeai_migrator',
            'perodeai_app'
        )
        AND (
            rolsuper
            OR rolcreatedb
            OR rolcreaterole
            OR rolreplication
            OR rolbypassrls
        )
    ) THEN 
        RAISE EXCEPTION
            'REstricted role has excessive privileges.';
    END IF;

    RAISE NOTICE 'PASS: Restricted role attributes.';

    -- Test 04: Runtime role cannot claim ownership.

    IF pg_has_role(
        'perodeai_app',
        'perodeai_owner',
        'MEMBER'
    ) THEN 
        RAISE EXCEPTION
            'Runtime role is a member of an owner role.';
    END IF;

    RAISE NOTICE 'PASS: Runtime ownership iolation';

    -- Test 05: Migrator has controlled membership

    IF NOT pg_has_role (
        'perodeai_migrator',
        'perodeai_owner',
        'MEMBER'
    ) THEN 
        RAISE EXCEPTION
            'Migrator lacks owner role membership';
    END IF;

    IF pg_has_role (
        'perodeai_migrator',
        'perodeai_owner',
        'USAGE'
    ) THEN 
        RAISE EXCEPTION
            'MIgator inherits ownership automatically.';
    END IF;

    RAISE NOTICE 'PASS: Explicit migration authority.';

    -- Test 06: Runtime cannot create database objects in any application schema.

    FOREACH schema_name IN ARRAY required_schemas
    LOOP
        IF has_schema_privilege(
            'perodeai_app',
            schema_name,
            'CREATE'
        ) THEN 
            RAISE EXCEPTION 
                'Runtime can create objects in %', schema_name;
        END IF;
    END LOOP;

    RAISE NOTICE 'PASS: Runtime DDL restrictions.';

    -- Test 07: Public schema is restricted.

    IF has_schema_privilege(
        'perodeai_app',
        'public',
        'CREATE'
    ) OR has_schema_privilege (
        'perodeai_app',
        'public',
        'USAGE'
    ) THEN 
        RAISE EXCEPTION
            'Public schema remains accessible';
    END IF;

    RAISE NOTICE 'PASS: Public schema restrictions.';

    -- Test 08: Runtime cannot create schemas or temporary tables.

    IF has_database_privilege(
        'perodeai_app',
        current_database(),
        'CREATE'
    ) OR has_database_privilege (
        'perodeai_app',
        current_database(),
        'TEMP'
    ) THEN 
        RAISE EXCEPTION
            'Runtime has excessive database privileges';
    END IF;

    RAISE NOTICE 'PASS: Database privilege restrictions.';

    -- Test 09: Governance data namespace is restricted.

    IF has_schema_privilege (
        'perodeai_app',
        'governance',
        'USAGE'
    ) THEN 
        RAISE EXCEPTION 
            'Runtime has premature governance access.';
    END IF;

    RAISE NOTICE 'PASS: Governance access restriction.';

END;
$test$;

-- Create rollback-only objects to verify default privileges on newly created objects.

SET LOCAL ROLE perodeai_owner;

CREATE TABLE platform._day002_acl_probe (
    id BIGINT PRIMARY KEY
);

CREATE FUNCTION platform._day002_acl_probe_fn ()
RETURNS INTEGER
LANGUAGE SQL AS 'SELECT 1';

RESET ROLE;

DO $test$
BEGIN
    -- Test 10: New tables must not automatically grant runtime data access.

    IF has_table_privilege (
        'perodeai_app',
        'platform._day002_acl_probe',
        'SELECT'
    ) OR has_table_privilege (
        'perodeai_app',
        'platform._day002_acl_probe',
        'INSERT'
    ) OR has_table_privilege (
        'perodeai_app',
        'platform._day002_acl_probe',
        'UPDATE'
    ) OR has_table_privilege (
        'perodeai_app',
        'platform._day002_acl_probe',
        'DELETE'
    ) THEN 
        RAISE EXCEPTION
            'New table grants automatic runtime access.';
    END IF;

    RAISE NOTICE 'PASS: Default table privileges.';

    -- Test 11: New functions are not automatically executable by the application.

    IF has_function_privilege (
        'perodeai_app',
        'platform._day002_acl_probe_fn()',
        'EXECUTE'
    ) THEN 
        RAISE EXCEPTION
            'New function grants automatic execution.';
    END IF;

    RAISE NOTICE 'PASS: Default function privileges';

    RAISE NOTICE 'ALL DATABASE FOUNDATIONS TESTS PASSED';

END;
$test$;

-- No test objects are retained.
ROLLBACK;