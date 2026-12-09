-- PerodeAI Commerce
-- Infrastructure bootstrap: database roles

CREATE ROLE perodeai_owner
    NOLOGIN
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

CREATE ROLE perodeai_migrator
    LOGIN
    NOINHERIT
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;

CREATE ROLE perodeai_app
    LOGIN
    NOINHERIT
    NOSUPERUSER
    NOCREATEDB
    NOCREATEROLE
    NOREPLICATION
    NOBYPASSRLS;


-- Migration authority must be explicitly assumed.
GRANT perodeai_owner 
TO perodeai_migrator
WITH INHERIT FALSE, SET TRUE, ADMIN FALSE;

-- Remove implicit database access.
REVOKE ALL PRIVILEGES
ON DATABASE perodeai_commerce
FROM PUBLIC;

-- Grant connection access only to the authorized login roles.
GRANT CONNECT
ON DATABASE perodeai_commerce
TO perodeai_migrator, perodeai_app;