DO $block$
DECLARE
    v_role RECORD;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_roles
        WHERE rolname = 'perodeai_worker'
    ) THEN
        CREATE ROLE perodeai_worker
            LOGIN
            NOINHERIT
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOREPLICATION
            NOBYPASSRLS;
    END IF;

    SELECT *
    INTO STRICT v_role
    FROM pg_roles
    WHERE rolname = 'perodeai_worker';

    IF NOT v_role.rolcanlogin
       OR v_role.rolinherit
       OR v_role.rolsuper
       OR v_role.rolcreatedb
       OR v_role.rolcreaterole
       OR v_role.rolreplication
       OR v_role.rolbypassrls
       OR EXISTS (
           SELECT 1
           FROM pg_auth_members
           WHERE member = v_role.oid
              OR roleid = v_role.oid
       )
    THEN
        RAISE EXCEPTION
            'Unsafe background worker role';
    END IF;
END;
$block$;

GRANT CONNECT ON DATABASE perodeai_commerce
TO perodeai_worker;

SET password_encryption = 'scram-sha-256';

ALTER ROLE perodeai_worker
    PASSWORD :'ci_worker_password';

ALTER ROLE perodeai_worker
IN DATABASE perodeai_commerce
SET search_path = pg_catalog;

ALTER ROLE perodeai_worker
IN DATABASE perodeai_commerce
SET timezone = 'UTC';