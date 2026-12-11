-- PerodeAI Commerce
-- Day 03: Tenant provisioning authority.

DO $migration$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_roles
        WHERE rolname = 'perodeai_tenant_operator'
    ) THEN
        EXECUTE 'CREATE ROLE perodeai_tenant_operator
            LOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS';
    END IF;
END;
$migration$;

ALTER ROLE perodeai_tenant_operator
    WITH LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
    NOREPLICATION NOBYPASSRLS;

GRANT CONNECT
ON DATABASE perodeai_commerce TO perodeai_tenant_operator;

ALTER ROLE perodeai_tenant_operator
IN DATABASE perodeai_commerce
SET search_path TO pg_catalog;

ALTER ROLE perodeai_tenant_operator
IN DATABASE perodeai_commerce
SET timezone TO 'UTC';

-- All subsequent application objects must be created under the non-login owner role.

SET LOCAL ROLE perodeai_owner;