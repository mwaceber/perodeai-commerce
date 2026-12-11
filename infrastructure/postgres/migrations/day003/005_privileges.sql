-- PerodeAI Commerce
-- Day003: Explicit privilege enforcements.

-- Prevent uncontrolled execution.

REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA identity, tenancy
FROM PUBLIC;

REVOKE ALL PRIVILEGES ON FUNCTION platform.touch_updated_at()
FROM PUBLIC;

-- Application runtime permissions.

GRANT SELECT ON TABLE
    tenancy.organizations,
    tenancy.memberships,
    tenancy.branches,
    tenancy.branch_assignments,
    tenancy.roles,
    tenancy.role_permissions
TO perodeai_app;

-- Restrict writable branch columns. THe runtime cannot change tenant ownership
-- primary identifiers or creation timestamps

GRANT INSERT (
    organization_id,
    code, name, status
)
ON TABLE tenancy.branches TO perodeai_app;

GRANT UPDATE (name, status) ON TABLE tenancy.branches TO perodeai_app;

-- Application authorization functions.

GRANT EXECUTE ON FUNCTION tenancy.current_organization_id() TO perodeai_app;

GRANT EXECUTE ON FUNCTION tenancy.current_principal_id() TO perodeai_app;

GRANT EXECUTE ON FUNCTION tenancy.set_context(UUID, UUID) TO perodeai_app;

GRANT EXECUTE ON FUNCTION tenancy.has_permission(TEXT) TO perodeai_app;

GRANT EXECUTE ON FUNCTION tenancy.can_access_branch(UUID, TEXT) TO perodeai_app;

-- Tenant operator permission.

GRANT USAGE ON SCHEMA identity, tenancy TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION identity.register_principal(UUID) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.onboard_organization (
    UUID, UUID, TEXT, TEXT, TEXT, TEXT, TEXT, UUID, TEXT, TEXT
) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.add_member (
    UUID, UUID, TEXT, TEXT
) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.assign_branch (
    UUID, UUID, UUID
) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.unassign_branch (
    UUID, UUID, UUID
) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.set_membership_status (
    UUID, UUID, TEXT
) TO perodeai_tenant_operator;

GRANT EXECUTE ON FUNCTION tenancy.set_organization_status (
    UUID, TEXT
) TO perodeai_tenant_operator;

-- Infrastructure migration history.

INSERT INTO platform.infrastructure_migrations (
    migration_id, sha256
)
VALUES (
    'day003_tenancy_foundation', :'migration_sha256'
)
ON CONFLICT (migration_id) DO UPDATE
SET sha256 = EXCLUDED.sha256,
    applied_at = statement_timestamp(),
    applied_by = SESSION_USER;

RESET ROLE;
