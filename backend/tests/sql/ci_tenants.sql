-- PerodeAI Commerce
-- Disposable CI database fixtures only.
-- Do not execute against a customer database.

BEGIN;

SET LOCAL ROLE perodeai_tenant_operator;

SELECT identity.register_principal(
    '10000000-0000-4000-8000-000000000011'
);

SELECT identity.register_principal(
    '10000000-0000-4000-8000-000000000012'
);

SELECT tenancy.onboard_organization(
    '20000000-0000-4000-8000-000000000011',
    '10000000-0000-4000-8000-000000000011',
    'ci-organization-alpha',
    'CI Organization Alpha',
    'retail',
    'TZS',
    'Africa/Dar_es_Salaam',
    '30000000-0000-4000-8000-000000000011',
    'Alpha Main'
);

SELECT tenancy.onboard_organization(
    '20000000-0000-4000-8000-000000000012',
    '10000000-0000-4000-8000-000000000012',
    'ci-organization-beta',
    'CI Organization Beta',
    'wholesale',
    'TZS',
    'Africa/Dar_es_Salaam',
    '30000000-0000-4000-8000-000000000012',
    'Beta Main'
);

RESET ROLE;

COMMIT;
