-- PerodeAI Commerce
-- Day 003: Organizational data model.

RESET ROLE;

DO $migration$
DECLARE
    object_signature TEXT;
BEGIN
    FOR object_signature IN
        SELECT p.oid::regprocedure::TEXT
        FROM pg_catalog.pg_proc AS p
        JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
        WHERE (n.nspname, p.proname) IN (
            ('platform', 'touch_updated_at'),
            ('platform', 'touch_update_at'),
            ('identity', 'register_principal'),
            ('tenancy', 'current_organization_id'),
            ('tenancy', 'current_principal_id'),
            ('tenancy', 'set_context'),
            ('tenancy', 'has_permission'),
            ('tenancy', 'can_access_branch'),
            ('tenancy', 'onboard_organization'),
            ('tenancy', 'add_member'),
            ('tenancy', 'assign_branch'),
            ('tenancy', 'unassign_branch'),
            ('tenancy', 'set_membership_status'),
            ('tenancy', 'set_organization_status')
        )
    LOOP
        EXECUTE format(
            'ALTER FUNCTION %s OWNER TO perodeai_owner',
            object_signature
        );
    END LOOP;

    FOR object_signature IN
        SELECT format('%I.%I', n.nspname, c.relname)
        FROM pg_catalog.pg_class AS c
        JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p')
            AND (n.nspname, c.relname) IN (
                ('platform', 'infrastructure_migrations'),
                ('identity', 'principals'),
                ('tenancy', 'organizations'),
                ('tenancy', 'roles'),
                ('tenancy', 'role_permissions'),
                ('tenancy', 'memberships'),
                ('tenancy', 'branches'),
                ('tenancy', 'branch_assignments')
            )
    LOOP
        EXECUTE format(
            'ALTER TABLE %s OWNER TO perodeai_owner',
            object_signature
        );
    END LOOP;
END;
$migration$;

SET LOCAL ROLE perodeai_owner;

DROP FUNCTION IF EXISTS platform.touch_update_at();

CREATE TABLE IF NOT EXISTS platform.infrastructure_migrations (
    migration_id TEXT PRIMARY KEY,

    sha256 TEXT NOT NULL 
        CHECK (sha256 ~ '^[0-9a-f]{64}$'),

    applied_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),
    
    applied_by NAME NOT NULL
        DEFAULT SESSION_USER
);

COMMENT ON TABLE platform.infrastructure_migrations IS 
    'History and checksums of applied infrastructure migrations.';

CREATE TABLE IF NOT EXISTS identity.principals (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),
    
    status TEXT NOT NULL
        DEFAULT 'active',
    
    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    CONSTRAINT principals_status_check 
        CHECK (status IN (
            'active', 'disabled'
        ))
);

COMMENT ON TABLE identity.principals IS
    'Stable global identities independent of authentication credentials.';

CREATE TABLE IF NOT EXISTS tenancy.organizations (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),
    
    slug TEXT NOT NULL UNIQUE,

    display_name TEXT NOT NULL,

    legal_name TEXT,

    business_type TEXT NOT NULL,

    status TEXT NOT NULL
        DEFAULT 'active',

    base_currency TEXT NOT NULL,

    timezone TEXT NOT NULL,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),
    
    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),
    
    CONSTRAINT organization_slug_check
        CHECK (
            char_length(btrim(display_name))
            BETWEEN 1 AND 200
        ),
    
    CONSTRAINT organization_legal_name_check
        CHECK (business_type IN (
            'retail',
            'wholesale',
            'services',
            'mixed',
            'other'
        )),
    
    CONSTRAINT organization_status_check
        CHECK (status IN (
            'active',
            'suspended'
        )),
    
    CONSTRAINT organization_currency_check
        CHECK (base_currency ~ '^[A-Z]{3}$'),

    CONSTRAINT organization_timezone_check
        CHECK (
            char_length(btrim(timezone))
            BETWEEN 1 AND 100
        )
);

COMMENT ON TABLE tenancy.organizations IS 
    'Customer organizations and primary tenant boundaries.';

CREATE TABLE IF NOT EXISTS tenancy.roles (
    code TEXT PRIMARY KEY,

    name TEXT NOT NULL UNIQUE,

    description TEXT NOT NULL
);

INSERT INTO tenancy.roles (
    code,
    name,
    description
)
VALUES 
    (
        'owner',
        'Organization Owner',
        'Primary organizational authority'
    ),
    (
        'admin',
        'Administrator',
        'Organization-wide operational administration'
    ),
    (
        'manager',
        'Manager',
        'Authorized operational management'
    ),
    (
        'staff',
        'Staff Member',
        'Authorized operational activities'
    ),
    (
        'analyst',
        'Analyst',
        'Authorized analytical and reporting access'
    )
ON CONFLICT (code) DO NOTHING;


CREATE TABLE IF NOT EXISTS tenancy.role_permissions (
    role_code TEXT NOT NULL
        REFERENCES tenancy.roles (code),
    
    permission_code TEXT NOT NULL,

    PRIMARY KEY (
        role_code,
        permission_code
    ),

    CONSTRAINT role_permission_format_check
        CHECK (
            permission_code ~
                '^[a-z][a-z0-9_]*([.][a-z][a-z0-9_]*)+$'
        )
);

INSERT INTO tenancy.role_permissions (
    role_code, permission_code
)
VALUES
    -- Owner
    ('owner', 'organization.read'),
    ('owner', 'membership.read'),
    ('owner', 'branch.read'),
    ('owner', 'branch.create'),
    ('owner', 'branch.update'),

    -- Administrator
    ('admin', 'organization.read'),
    ('admin', 'membership.read'),
    ('admin', 'branch.read'),
    ('admin', 'branch.create'),
    ('admin', 'branch.update'),

    -- Manager
    ('manager', 'organization.read'),
    ('manager', 'branch.read'),
    ('manager', 'branch.update'),

    -- Staff
    ('staff', 'organization.read'),
    ('staff', 'branch.read'),

    -- Analyst
    ('analyst', 'organization.read'),
    ('analyst', 'branch.read')
ON CONFLICT (role_code, permission_code) DO NOTHING;

CREATE TABLE IF NOT EXISTS tenancy.memberships (
        organization_id UUID NOT NULL
            REFERENCES tenancy.organizations(id),
        
        principal_id UUID NOT NULL
            REFERENCES identity.principals(id),
        
        role_code TEXT NOT NULL
            REFERENCES tenancy.roles(code),
        
        status TEXT NOT NULL
            DEFAULT 'active',
        
        branch_scope TEXT NOT NULL,

        created_at TIMESTAMPTZ NOT NULL
            DEFAULT NOW(),
        
        updated_at TIMESTAMPTZ NOT NULL
            DEFAULT NOW(),
        
        PRIMARY KEY (organization_id, principal_id),

        CONSTRAINT membeship_status_check
            CHECK (status IN ('active', 'revoked')),
        
        CONSTRAINT memberships_branch_scope_check
            CHECK (role_code NOT IN ('admin', 'owner') OR branch_scope = 'all')
    );

CREATE INDEX IF NOT EXISTS memberships_principal_org_idx
ON tenancy.memberships (principal_id, organization_id);

COMMENT ON TABLE tenancy.memberships IS 
    'Organization-specific identity, role and access relationship.';

CREATE TABLE IF NOT EXISTS tenancy.branches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL REFERENCES tenancy.organizations(id),

    code TEXT NOT NULL,

    name TEXT NOT NULL,

    status TEXT NOT NULL DEFAULT 'active',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT branches_org_id_unique UNIQUE(organization_id, id),

    CONSTRAINT branches_org_code_unique UNIQUE(organization_id, code),

    CONSTRAINT branches_code_check CHECK (code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$'),

    CONSTRAINT branches_name_check CHECK (char_length (btrim(name)) BETWEEN 1 AND 200),

    CONSTRAINT branches_status_check CHECK (status IN ('active', 'inactive'))
);

ALTER TABLE tenancy.branches
    DROP CONSTRAINT IF EXISTS branches_code_check;
ALTER TABLE tenancy.branches
    ADD CONSTRAINT branches_code_check
    CHECK (code ~ '^[A-Z0-9][A-Z0-9_-]{0,31}$');

COMMENT ON TABLE tenancy.branches IS
    'Physical or organizational operational locations within a tenant.';

CREATE TABLE IF NOT EXISTS tenancy.branch_assignments (
    organization_id UUID NOT NULL,

    principal_id UUID NOT NULL,

    branch_id UUID NOT NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (organization_id, principal_id, branch_id),

    CONSTRAINT branch_assigment_membership_fk 
        FOREIGN KEY (organization_id, principal_id) 
        REFERENCES tenancy.memberships (organization_id, principal_id),
    
    CONSTRAINT branch_assignment_branch_fk
        FOREIGN KEY (organization_id, branch_id)
        REFERENCES tenancy.branches (organization_id, id)
);

CREATE INDEX IF NOT EXISTS branch_assignment_branch_idx 
ON tenancy.branch_assignments (organization_id, branch_id);

COMMENT ON TABLE tenancy.branch_assignments IS
    'Explicit branch access for branch-restricted memberships.';

CREATE OR REPLACE FUNCTION platform.touch_updated_at ()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path  = pg_catalog, pg_temp AS $function$
BEGIN
    NEW.updated_at := statement_timestamp();
    RETURN NEW;
END;
$function$;

DROP TRIGGER IF EXISTS principals_touch_updated_at ON identity.principals;
CREATE TRIGGER principals_touch_updated_at
BEFORE UPDATE ON identity.principals FOR EACH ROW
EXECUTE FUNCTION platform.touch_updated_at();

DROP TRIGGER IF EXISTS organizations_touch_updated_at ON tenancy.organizations;
CREATE TRIGGER organizations_touch_updated_at
BEFORE UPDATE ON tenancy.organizations FOR EACH ROW
EXECUTE FUNCTION platform.touch_updated_at();

DROP TRIGGER IF EXISTS memberships_touch_updated_at ON tenancy.memberships;
CREATE TRIGGER memberships_touch_updated_at
BEFORE UPDATE ON tenancy.memberships FOR EACH ROW 
EXECUTE FUNCTION platform.touch_updated_at();

DROP TRIGGER IF EXISTS branches_touch_updated_at ON tenancy.branches;
CREATE TRIGGER branches_touch_updated_at
BEFORE UPDATE ON tenancy.branches FOR EACH ROW 
EXECUTE FUNCTION platform.touch_updated_at();