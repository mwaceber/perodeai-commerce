-- PerodeAI Commerce
-- Day003: Controlled tenant provisioning

CREATE OR REPLACE FUNCTION identity.register_principal (
    p_principal_id UUID 
)
RETURNS UUID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    INSERT INTO identity.principals (id, status)
    VALUES (p_principal_id, 'active');
    RETURN p_principal_id;
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.onboard_organization (
    p_organization_id UUID,
    p_owner_id UUID,
    p_slug TEXT,
    p_display_name TEXT,
    p_business_type TEXT,
    p_base_currency TEXT,
    p_timezone TEXT,
    p_branch_id UUID,
    p_branch_name TEXT,
    p_legal_name TEXT DEFAULT NULL
)
RETURNS UUID LANGUAGE plpgsql 
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    -- Validate the owner identity.

    IF NOT EXISTS (
        SELECT 1 FROM identity.principals
        WHERE id = p_owner_id AND status = 'active'
    ) THEN RAISE EXCEPTION 
        'An active owner identity is required.' USING ERRCODE = '22023';
    END IF;

    -- Validate organizational timezone.

    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_timezone_names
        WHERE name = p_timezone
    ) THEN RAISE EXCEPTION
        'Unsupported timezone.' USING ERRCODE = '22023';
    END IF;

    -- Create the organization.

    INSERT INTO tenancy.organizations (
        id,
        slug,
        display_name,
        legal_name,
        business_type,
        base_currency,
        timezone,
        status 
    )
    VALUES (
        p_organization_id,
        p_slug,
        btrim(p_display_name),
        btrim(p_legal_name),
        p_business_type,
        p_base_currency,
        p_timezone,
        'active'
    );

    -- Establish the initial owner.

    INSERT INTO tenancy.memberships (
        organization_id,
        principal_id,
        role_code,
        branch_scope,
        status
    )
    VALUES (
        p_organization_id,
        p_owner_id,
        'owner',
        'all',
        'active'
    );

    -- Establish the initial branch

    INSERT INTO tenancy.branches (
        id,
        organization_id,
        code,
        name,
        status
    )
    VALUES (
        p_branch_id,
        p_organization_id,
        'MAIN',
        btrim(p_branch_name),
        'active'
    );

    RETURN p_organization_id;
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.add_member (
    p_organizatio_id UUID,
    p_principal_id UUID,
    p_role_code TEXT,
    p_branch_scope TEXT
)
RETURNS VOID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
DECLARE
    p_organization_id ALIAS FOR $1;
BEGIN
    -- Primary ownership is not assigned through ordinary membership provisioning.

    IF p_role_code IS NULL OR p_role_code NOT IN (
        'admin', 'manager', 'staff', 'analyst'
    )
    THEN RAISE EXCEPTION 'Unsupported membership role.' USING ERRCODE = '22023';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM tenancy.organizations
        WHERE id = p_organization_id AND status = 'active'    
    )
    THEN RAISE EXCEPTION 'An active organization is required.' USING ERRCODE = '22023';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM identity.principals
        WHERE id = p_principal_id AND status = 'active'
    )
    THEN RAISE EXCEPTION 'An active identity is required.' USING ERRCODE = '22023';
    END IF;

    INSERT INTO tenancy.memberships (
        organization_id,
        principal_id,
        role_code,
        branch_scope,
        status
    )
    VALUES (
        p_organization_id,
        p_principal_id,
        p_role_code,
        p_branch_scope,
        'active'
    );
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.assign_branch (
    p_organization_id UUID,
    p_principal_id UUID,
    p_branch_id UUID
)
RETURNS VOID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    -- Lock the memberships against the concurrent changes to its access status.

    PERFORM 1 FROM tenancy.memberships
    WHERE organization_id = p_organization_id
        AND principal_id = p_principal_id
        AND status = 'active' AND branch_scope = 'assigned'
    
    FOR SHARE;

    IF NOT FOUND THEN RAISE EXCEPTION
        'An active branch-restricted membership is required.' USING ERRCODE = '22023';
    END IF;

    INSERT INTO tenancy.branch_assignments (
        organization_id,
        principal_id,
        branch_id
    )
    VALUES (
        p_organization_id,
        p_principal_id,
        p_branch_id
    );
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.unassign_branch (
    p_organization_id UUID,
    p_principal_id UUID,
    p_branch_id UUID
)
RETURNS BOOLEAN LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    DELETE FROM tenancy.branch_assignments
    WHERE organization_id = p_organization_id
        AND principal_id = p_principal_id
        AND branch_id = p_branch_id;
    RETURN FOUND;
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.set_membership_status (
    p_organization_id UUID,
    p_principal_id UUID,
    p_status TEXT
)
RETURNS VOID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    IF p_status IS NULL OR p_status NOT IN ('active', 'revoked')
    THEN RAISE EXCEPTION 'Unsupported membership status' USING ERRCODE = '22023';
    END IF;

    IF p_status = 'active' AND NOT EXISTS (
        SELECT 1 FROM identity.principals
        WHERE id = p_principal_id AND status = 'active'
    )
    THEN RAISE EXCEPTION 'Identity is not found' USING ERRCODE = '22023';
    END IF;

    UPDATE tenancy.memberships SET status = p_status

    WHERE organization_id = p_organization_id
        AND principal_id = p_principal_id
        AND role_code <> 'owner';
    
    IF NOT FOUND THEN RAISE EXCEPTION
        'Membership not found or protected owner membership' USING ERRCODE = '22023';
    END IF;

    -- Remove branch-level grants upon revocation. Reactivation will
    -- not silently restore them

    IF p_status = 'revoked' THEN DELETE FROM tenancy.branch_assignments
        WHERE organization_id = p_organization_id
            AND principal_id = p_principal_id;
    END IF;
END;
$function$;

CREATE OR REPLACE FUNCTION tenancy.set_organization_status (
    p_organization_id UUID,
    p_status TEXT
)
RETURNS VOID LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp 
AS $function$
BEGIN
    IF p_status IS NULL OR p_status NOT IN ('active', 'suspended')
    THEN RAISE EXCEPTION 'Unsupported organization status' USING ERRCODE = '22023';
    END IF;

    UPDATE tenancy.organizations SET status = p_status
    WHERE id = p_organization_id;

    IF NOT FOUND THEN RAISE EXCEPTION 'Organization not found.' USING ERRCODE = '22023';
    END IF;
END;
$function$;