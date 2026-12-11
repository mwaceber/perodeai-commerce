-- PerodeAI Commerce
-- Day003: Tenant context and authorization 

CREATE OR REPLACE FUNCTION tenancy.current_organization_id ()
RETURNS UUID LANGUAGE SQL STABLE
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT NULLIF (current_setting ('perodeai.organization_id', TRUE), '')::UUID;
$function$;

CREATE OR REPLACE FUNCTION tenancy.current_principal_id ()
RETURNS UUID LANGUAGE SQL STABLE
SET search_path = pg_catalog, pg_temp 
AS $function$
    SELECT NULLIF (current_setting ('perodeai.principal_id', TRUE), '')::UUID;
$function$;

CREATE OR REPLACE FUNCTION tenancy.set_context (
    p_principal_id UUID,
    p_organization_id UUID
)
RETURNS VOID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    IF p_principal_id IS NULL OR p_organization_id IS NULL
    THEN RAISE EXCEPTION
        'Identity and organization context are required'
        USING ERRCODE = '22023';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM tenancy.memberships AS m

        JOIN identity.principals AS p 
            ON p.id = m.principal_id

        JOIN tenancy.organizations AS o 
            ON o.id = m.organization_id
        
        WHERE m.principal_id = p_principal_id
            AND m.organization_id = p_organization_id
            AND m.status = 'active' AND o.status = 'active' AND p.status = 'active'
    ) THEN RAISE EXCEPTION 'Organization access denied' USING ERRCODE = '42501';
    END IF;

    PERFORM set_config (
        'perodeai.principal_id', p_principal_id::TEXT, TRUE 
    );

    PERFORM set_config (
        'perodeai.organization_id', p_organization_id::TEXT, TRUE 
    );
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.has_permission (
    p_permission_code TEXT
)
RETURNS BOOLEAN LANGUAGE SQL STABLE 
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
    SELECT EXISTS (
        SELECT 1 FROM tenancy.memberships AS m 

        JOIN tenancy.role_permissions AS rp 
            ON rp.role_code = m.role_code

        JOIN identity.principals AS p
            ON p.id = m.principal_id
        
        JOIN tenancy.organizations AS o 
            ON o.id = m.organization_id

        WHERE m.organization_id = tenancy.current_organization_id()
            AND m.principal_id = tenancy.current_principal_id()
            AND m.status = 'active' AND o.status = 'active' AND p.status = 'active'
            AND rp.permission_code = p_permission_code
    );
$function$;

CREATE OR REPLACE FUNCTION tenancy.can_access_branch (
    p_branch_id UUID, p_permission_code TEXT 
)
RETURNS BOOLEAN LANGUAGE SQL STABLE
SECURITY DEFINER SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT tenancy.has_permission (p_permission_code) 
    AND EXISTS ( 
        SELECT 1 FROM tenancy.memberships AS m 

        WHERE m.organization_id = tenancy.current_organization_id()

        AND m.principal_id = tenancy.current_principal_id ()

        AND m.status = 'active'

        AND ( m.branch_scope = 'all' OR EXISTS (
            SELECT 1 FROM tenancy.branch_assignments AS ba 
            WHERE ba.organization_id = m.organization_id
                AND ba.principal_id = m.principal_id
                AND ba.branch_id = p_branch_id
        ) )
        );
$function$;

-- Enable Row-Level Security
ALTER TABLE identity.principals ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.organizations ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.memberships ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.branches ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.branch_assignments ENABLE ROW LEVEL SECURITY;

-- Apply RLS to object owners as well.

ALTER TABLE identity.principals FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.organizations FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.memberships FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.branches FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.branch_assignments FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS principals_owner_access ON identity.principals;
CREATE POLICY principals_owner_access ON identity.principals
FOR ALL TO perodeai_owner USING(TRUE) WITH CHECK (TRUE);

DROP POLICY IF EXISTS organizations_owner_access ON tenancy.organizations;
CREATE POLICY organizations_owner_access ON tenancy.organizations
FOR ALL TO perodeai_owner USING (TRUE) WITH CHECK (TRUE);

DROP POLICY IF EXISTS memberships_owner_access ON tenancy.memberships;
CREATE POLICY memberships_owner_access ON tenancy.memberships
FOR ALL TO perodeai_owner USING (TRUE) WITH CHECK (TRUE);

DROP POLICY IF EXISTS branches_owner_access ON tenancy.branches;
CREATE POLICY branches_owner_access ON tenancy.branches
FOR ALL TO perodeai_owner USING (TRUE) WITH CHECK (TRUE);

DROP POLICY IF EXISTS branch_assignments_owner_access ON tenancy.branch_assignments;
CREATE POLICY branch_assignments_owner_access ON tenancy.branch_assignments
FOR ALL TO perodeai_owner USING (TRUE) WITH CHECK (TRUE);

DROP POLICY IF EXISTS organization_app_select ON tenancy.organizations;
CREATE POLICY organization_app_select ON tenancy.organizations
FOR SELECT TO perodeai_app 
USING ( 
        id = tenancy.current_organization_id()
        AND tenancy.has_permission ('organization.read')
);

DROP POLICY IF EXISTS memberships_app_select ON tenancy.memberships;
CREATE POLICY memberships_app_select ON tenancy.memberships
FOR SELECT TO perodeai_app
USING (
    organization_id = tenancy.current_organization_id()
    AND tenancy.has_permission ('organization.read')
    AND (principal_id = tenancy.current_principal_id()
        OR tenancy.has_permission ('membership.read')
    )
);

DROP POLICY IF EXISTS branches_app_select ON tenancy.branches;
CREATE POLICY branches_app_select ON tenancy.branches
FOR SELECT TO perodeai_app
USING (
    organization_id = tenancy.current_organization_id()
    AND tenancy.can_access_branch (id, 'branch.read')
);

DROP POLICY IF EXISTS branches_app_insert ON tenancy.branches;
CREATE POLICY branches_app_insert ON tenancy.branches
FOR INSERT TO perodeai_app
WITH CHECK (
    organization_id = tenancy.current_organization_id()
    AND tenancy.has_permission ('branch.create')
);

DROP POLICY IF EXISTS branches_app_update ON tenancy.branches;
CREATE POLICY branches_app_update ON tenancy.branches
FOR UPDATE TO perodeai_app
USING (
    organization_id = tenancy.current_organization_id()
    AND tenancy.can_access_branch (id, 'branch.update')
)
WITH CHECK (
    organization_id = tenancy.current_organization_id()
    AND tenancy.can_access_branch (id, 'branch.update')
);

DROP POLICY IF EXISTS branch_assignments_app_select ON tenancy.branch_assignments;
CREATE POLICY branch_assignments_app_select ON tenancy.branch_assignments
FOR SELECT TO perodeai_app
USING (
    organization_id = tenancy.current_organization_id()
    AND tenancy.has_permission ('organization.read')
    AND (principal_id = tenancy.current_principal_id()
        OR tenancy.has_permission ('membership.read')
    )
);