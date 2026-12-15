-- PerodeAI Commerce
-- Infrastructure bootstrap: Access control

-- Prevent uncontrolled use of the public schema.
REVOKE ALL PRIVILEGES
ON SCHEMA PUBLIC
FROM public;

-- Explicitly remove public access to application schemas
REVOKE ALL PRIVILEGES
ON SCHEMA
    platform,
    identity,
    tenancy,
    commerce_catalog,
    commerce_sales,
    commerce_inventory,
    commerce_finance,
    commerce_crm,
    commerce_procurement,
    analytics,
    ml,
    decisions,
    ai,
    governance,
    operations
FROM public;

-- Initial application namespace access
-- Table privileges will be granted separately by migrations.
GRANT USAGE
ON SCHEMA
    platform,
    identity,
    tenancy
TO perodeai_app;

-- Prevent automatic PUBLIC access to future objects.
ALTER DEFAULT PRIVILEGES FOR ROLE perodeai_owner
    REVOKE ALL ON TABLES FROM public;

ALTER DEFAULT PRIVILEGES FOR ROLE perodeai_owner
    REVOKE ALL ON SEQUENCES FROM public;

ALTER DEFAULT PRIVILEGES FOR ROLE perodeai_owner
    REVOKE EXECUTE ON FUNCTIONS FROM public;

ALTER DEFAULT PRIVILEGES FOR ROLE perodeai_owner
    REVOKE USAGE ON TYPES FROM public;


-- Restrict namespace resolution.
ALTER ROLE perodeai_migrator
IN DATABASE perodeai_commerce
SET search_path TO platform;

ALTER ROLE perodeai_app
IN DATABASE perodeai_commerce
SET search_path TO platform;

-- Standardize database session time zones.
ALTER ROLE perodeai_migrator
IN DATABASE perodeai_commerce
SET timezone TO 'UTC';

ALTER ROLE perodeai_app
IN DATABASE perodeai_commerce
SET timezone TO 'UTC';