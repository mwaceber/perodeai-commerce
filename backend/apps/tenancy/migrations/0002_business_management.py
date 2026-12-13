from django.db import migrations

SQL = r"""
CREATE TABLE tenancy.organization_settings (
    organization_id UUID PRIMARY KEY
        REFERENCES tenancy.organizations(id),

    language_code TEXT NOT NULL
        DEFAULT 'en'
        CHECK (language_code IN ('en', 'sw')),

    week_starts_on SMALLINT NOT NULL
        DEFAULT 1
        CHECK (week_starts_on BETWEEN 1 AND 7),

    receipt_footer TEXT NOT NULL
        DEFAULT ''
        CHECK (char_length(receipt_footer) <= 500),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW()
);

CREATE TRIGGER organization_settings_touch
BEFORE UPDATE ON tenancy.organization_settings
FOR EACH ROW
EXECUTE FUNCTION platform.touch_updated_at();

INSERT INTO tenancy.organization_settings (
    organization_id
)
SELECT id
FROM tenancy.organizations;
"""

SQL += r"""
CREATE TABLE tenancy.employee_invitations (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    invited_by UUID NOT NULL
        REFERENCES identity.principals(id),

    email TEXT NOT NULL
        CHECK (
            email = lower(btrim(email))
            AND char_length(email) BETWEEN 3 AND 254
        ),

    role_code TEXT NOT NULL
        REFERENCES tenancy.roles(code)
        CHECK (
            role_code IN (
                'admin', 'manager', 'staff', 'analyst'
            )
        ),

    branch_scope TEXT NOT NULL
        CHECK (branch_scope IN ('all', 'assigned')),

    branch_ids UUID[] NOT NULL
        DEFAULT ARRAY[]::UUID[],

    token_digest TEXT NOT NULL UNIQUE
        CHECK (token_digest ~ '^[0-9a-f]{64}$'),

    status TEXT NOT NULL
        DEFAULT 'pending'
        CHECK (
            status IN (
                'pending', 'accepted', 'cancelled'
            )
        ),

    accepted_by UUID
        REFERENCES identity.principals(id),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    expires_at TIMESTAMPTZ NOT NULL,

    resolved_at TIMESTAMPTZ,

    CHECK (expires_at > created_at),

    CHECK (
        role_code <> 'admin'
        OR branch_scope = 'all'
    ),

    CHECK (
        branch_scope <> 'all'
        OR cardinality(branch_ids) = 0
    ),

    CHECK (
        (status = 'pending'
         AND resolved_at IS NULL
         AND accepted_by IS NULL)

        OR

        (status = 'accepted'
         AND resolved_at IS NOT NULL
         AND accepted_by IS NOT NULL)

        OR

        (status = 'cancelled'
         AND resolved_at IS NOT NULL
         AND accepted_by IS NULL)
    )
);

CREATE UNIQUE INDEX employee_invites_pending_unique
ON tenancy.employee_invitations (
    organization_id,
    email
)
WHERE status = 'pending';

CREATE INDEX employee_invites_org_time_idx
ON tenancy.employee_invitations (
    organization_id,
    created_at DESC
);
"""

SQL += r"""
CREATE UNIQUE INDEX memberships_primary_owner_unique
ON tenancy.memberships (
    organization_id
)
WHERE role_code = 'owner';


CREATE TABLE tenancy.ownership_transfers (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    from_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    to_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    status TEXT NOT NULL
        DEFAULT 'pending'
        CHECK (
            status IN (
                'pending', 'accepted', 'cancelled'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    expires_at TIMESTAMPTZ NOT NULL,

    resolved_at TIMESTAMPTZ,

    CHECK (
        from_principal_id <> to_principal_id
    ),

    CHECK (expires_at > created_at),

    CHECK (
        (status = 'pending' AND resolved_at IS NULL)
        OR
        (status <> 'pending' AND resolved_at IS NOT NULL)
    ),

    FOREIGN KEY (
        organization_id,
        from_principal_id
    )
    REFERENCES tenancy.memberships (
        organization_id,
        principal_id
    ),

    FOREIGN KEY (
        organization_id,
        to_principal_id
    )
    REFERENCES tenancy.memberships (
        organization_id,
        principal_id
    )
);

CREATE UNIQUE INDEX ownership_transfer_pending_unique
ON tenancy.ownership_transfers (
    organization_id
)
WHERE status = 'pending';
"""

SQL += r"""
CREATE TABLE operations.onboarding_requests (
    principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    idempotency_key UUID NOT NULL,

    request_payload JSONB NOT NULL,

    organization_id UUID
        REFERENCES tenancy.organizations(id),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    PRIMARY KEY (
        principal_id,
        idempotency_key
    ),

    CHECK (
        jsonb_typeof(request_payload) = 'object'
    )
);
"""

SQL += r"""
CREATE TABLE governance.organization_events (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    actor_principal_id UUID,

    request_id UUID,

    database_session_role NAME NOT NULL
        DEFAULT SESSION_USER,

    event TEXT NOT NULL,

    entity_id UUID,

    details JSONB NOT NULL
        DEFAULT '{}'::JSONB,

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp()
);

CREATE INDEX organization_events_org_time_idx
ON governance.organization_events (
    organization_id,
    occurred_at DESC,
    id
);

CREATE INDEX organization_events_actor_idx
ON governance.organization_events (
    actor_principal_id,
    occurred_at DESC
);
"""

SQL += r"""
ALTER TABLE tenancy.organization_settings
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.employee_invitations
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE tenancy.ownership_transfers
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE operations.onboarding_requests
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE governance.organization_events
    ENABLE ROW LEVEL SECURITY;


ALTER TABLE tenancy.organization_settings
    FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.employee_invitations
    FORCE ROW LEVEL SECURITY;

ALTER TABLE tenancy.ownership_transfers
    FORCE ROW LEVEL SECURITY;

ALTER TABLE operations.onboarding_requests
    FORCE ROW LEVEL SECURITY;

ALTER TABLE governance.organization_events
    FORCE ROW LEVEL SECURITY;


CREATE POLICY organization_settings_owner
ON tenancy.organization_settings
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);

CREATE POLICY employee_invitations_owner
ON tenancy.employee_invitations
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);

CREATE POLICY ownership_transfers_owner
ON tenancy.ownership_transfers
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);

CREATE POLICY onboarding_requests_owner
ON operations.onboarding_requests
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);

CREATE POLICY organization_events_owner
ON governance.organization_events
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);


REVOKE ALL ON TABLE
    tenancy.organization_settings,
    tenancy.employee_invitations,
    tenancy.ownership_transfers,
    operations.onboarding_requests,
    governance.organization_events

FROM PUBLIC, perodeai_app, perodeai_tenant_operator;
"""

SQL += r"""
CREATE FUNCTION governance.capture_organization_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_old JSONB := '{}'::JSONB;
    v_new JSONB := '{}'::JSONB;
    v_row JSONB;
    v_org UUID;
    v_entity UUID;
    v_actor UUID;
    v_request UUID;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        v_old := to_jsonb(OLD);
    END IF;

    IF TG_OP <> 'DELETE' THEN
        v_new := to_jsonb(NEW);
    END IF;

    IF TG_OP = 'DELETE' THEN
        v_row := v_old;
    ELSE
        v_row := v_new;
    END IF;

    IF TG_TABLE_NAME = 'organizations' THEN
        v_org := (v_row ->> 'id')::UUID;
    ELSE
        v_org := (v_row ->> 'organization_id')::UUID;
    END IF;

    v_entity := COALESCE(
        (v_row ->> 'id')::UUID,
        (v_row ->> 'principal_id')::UUID,
        v_org
    );

    v_actor := NULLIF(
        current_setting(
            'perodeai.audit_actor', TRUE
        ),
        ''
    )::UUID;

    IF v_actor IS NULL
       AND TG_TABLE_NAME = 'branches'
    THEN
        v_actor := tenancy.current_principal_id();
    END IF;

    v_request := NULLIF(
        current_setting(
            'perodeai.audit_request', TRUE
        ),
        ''
    )::UUID;

    INSERT INTO governance.organization_events (
        organization_id,
        actor_principal_id,
        request_id,
        event,
        entity_id,
        details
    )
    VALUES (
        v_org,
        v_actor,
        v_request,
        TG_TABLE_NAME || '.' || lower(TG_OP),
        v_entity,

        jsonb_strip_nulls(
            jsonb_build_object(
                'previous_status',
                v_old ->> 'status',

                'new_status',
                v_new ->> 'status',

                'previous_role',
                v_old ->> 'role_code',

                'new_role',
                v_new ->> 'role_code',

                'previous_scope',
                v_old ->> 'branch_scope',

                'new_scope',
                v_new ->> 'branch_scope',

                'branch_id',
                v_row ->> 'branch_id',

                'branch_code',
                v_row ->> 'code',

                'from_principal_id',
                v_row ->> 'from_principal_id',

                'to_principal_id',
                v_row ->> 'to_principal_id',

                'accepted_by',
                v_row ->> 'accepted_by',

                'previous_language',
                v_old ->> 'language_code',

                'new_language',
                v_new ->> 'language_code'
            )
        )
    );

    RETURN NULL;
END;
$function$;


CREATE TRIGGER organizations_audit
AFTER INSERT OR UPDATE
ON tenancy.organizations
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER memberships_audit
AFTER INSERT OR UPDATE
ON tenancy.memberships
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER branches_audit
AFTER INSERT OR UPDATE
ON tenancy.branches
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER branch_assignments_audit
AFTER INSERT OR DELETE
ON tenancy.branch_assignments
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER organization_settings_audit
AFTER INSERT OR UPDATE
ON tenancy.organization_settings
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER employee_invitations_audit
AFTER INSERT OR UPDATE
ON tenancy.employee_invitations
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();

CREATE TRIGGER ownership_transfers_audit
AFTER INSERT OR UPDATE
ON tenancy.ownership_transfers
FOR EACH ROW
EXECUTE FUNCTION governance.capture_organization_change();
"""

SQL += r"""
CREATE FUNCTION tenancy.require_customer_actor(
    p_actor UUID,
    p_session_version UUID,
    p_request UUID
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_email TEXT;
BEGIN
    SELECT u.email
    INTO v_email

    FROM identity.auth_users AS u

    JOIN identity.principals AS p
        ON p.id = u.principal_id

    WHERE u.principal_id = p_actor
      AND u.session_version = p_session_version
      AND u.is_active
      AND u.email_verified_at IS NOT NULL
      AND p.status = 'active'

    FOR SHARE OF u, p;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Account access denied'
            USING ERRCODE = '42501';
    END IF;

    PERFORM set_config(
        'perodeai.audit_actor',
        p_actor::TEXT,
        TRUE
    );

    PERFORM set_config(
        'perodeai.audit_request',
        COALESCE(p_request::TEXT, ''),
        TRUE
    );

    RETURN v_email;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.require_customer_org_role(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_request UUID
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
BEGIN
    -- Serialize management operations for this tenant.

    PERFORM 1
    FROM tenancy.organizations
    WHERE id = p_org
      AND status = 'active'
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Organization access denied'
            USING ERRCODE = '42501';
    END IF;

    PERFORM tenancy.require_customer_actor(
        p_actor,
        p_session_version,
        p_request
    );

    SELECT role_code
    INTO v_role

    FROM tenancy.memberships

    WHERE organization_id = p_org
      AND principal_id = p_actor
      AND status = 'active'

    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Organization access denied'
            USING ERRCODE = '42501';
    END IF;

    RETURN v_role;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.can_manage_role(
    p_actor_role TEXT,
    p_target_role TEXT
)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT COALESCE(
        (
            p_actor_role = 'owner'
            AND p_target_role IN (
                'admin', 'manager', 'staff', 'analyst'
            )
        )
        OR
        (
            p_actor_role = 'admin'
            AND p_target_role IN (
                'manager', 'staff', 'analyst'
            )
        ),
        FALSE
    );
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.validate_branch_scope(
    p_org UUID,
    p_role TEXT,
    p_scope TEXT,
    p_branches UUID[]
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_count INTEGER;
BEGIN
    IF p_scope IS NULL
       OR p_scope NOT IN ('all', 'assigned')
       OR p_branches IS NULL
       OR cardinality(p_branches) > 100
       OR array_position(p_branches, NULL) IS NOT NULL
    THEN
        RAISE EXCEPTION 'Invalid branch scope'
            USING ERRCODE = '22023';
    END IF;

    IF p_role IN ('owner', 'admin')
       AND p_scope <> 'all'
    THEN
        RAISE EXCEPTION 'Invalid administrative scope'
            USING ERRCODE = '22023';
    END IF;

    IF p_scope = 'all'
       AND cardinality(p_branches) <> 0
    THEN
        RAISE EXCEPTION 'Unexpected branch assignments'
            USING ERRCODE = '22023';
    END IF;

    SELECT COUNT(DISTINCT b.id)
    INTO v_count

    FROM tenancy.branches AS b

    WHERE b.organization_id = p_org
      AND b.id = ANY(p_branches)
      AND b.status = 'active';

    IF v_count <> cardinality(p_branches) THEN
        RAISE EXCEPTION 'Invalid branch assignments'
            USING ERRCODE = '22023';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_onboard(
    p_actor UUID,
    p_session_version UUID,
    p_key UUID,
    p_payload JSONB,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_existing_payload JSONB;
    v_org UUID;
BEGIN
    PERFORM tenancy.require_customer_actor(
        p_actor,
        p_session_version,
        p_request
    );

    IF p_key IS NULL
       OR p_payload IS NULL
       OR jsonb_typeof(p_payload) <> 'object'
    THEN
        RAISE EXCEPTION 'Invalid onboarding request'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO operations.onboarding_requests (
        principal_id,
        idempotency_key,
        request_payload
    )
    VALUES (
        p_actor,
        p_key,
        p_payload
    )
    ON CONFLICT (
        principal_id,
        idempotency_key
    )
    DO NOTHING;

    SELECT
        request_payload,
        organization_id

    INTO
        v_existing_payload,
        v_org

    FROM operations.onboarding_requests

    WHERE principal_id = p_actor
      AND idempotency_key = p_key

    FOR UPDATE;

    IF v_existing_payload IS DISTINCT FROM p_payload THEN
        RAISE EXCEPTION 'Idempotency key already used'
            USING ERRCODE = '23505';
    END IF;

    IF v_org IS NOT NULL THEN
        RETURN jsonb_build_object(
            'organization_id', v_org,
            'replayed', TRUE
        );
    END IF;

    -- Initial supported onboarding currencies.

    IF COALESCE(
        p_payload ->> 'base_currency', ''
    ) NOT IN (
        'TZS', 'USD', 'KES', 'UGX', 'RWF',
        'BIF', 'ZMW', 'MWK', 'CDF'
    ) THEN
        RAISE EXCEPTION 'Unsupported currency'
            USING ERRCODE = '22023';
    END IF;

    v_org := gen_random_uuid();

    PERFORM tenancy.onboard_organization(
        v_org,

        p_actor,

        p_payload ->> 'slug',

        p_payload ->> 'display_name',

        p_payload ->> 'business_type',

        p_payload ->> 'base_currency',

        p_payload ->> 'timezone',

        gen_random_uuid(),

        p_payload ->> 'branch_name',

        p_payload ->> 'legal_name'
    );

    INSERT INTO tenancy.organization_settings (
        organization_id
    )
    VALUES (v_org);

    UPDATE operations.onboarding_requests

    SET organization_id = v_org

    WHERE principal_id = p_actor
      AND idempotency_key = p_key;

    RETURN jsonb_build_object(
        'organization_id', v_org,
        'replayed', FALSE
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_settings(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_changes JSONB,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
    v_result JSONB;
BEGIN
    v_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    IF p_changes IS NOT NULL THEN
        IF v_role NOT IN ('owner', 'admin') THEN
            RAISE EXCEPTION 'Settings access denied'
                USING ERRCODE = '42501';
        END IF;

        INSERT INTO tenancy.organization_settings (
            organization_id,
            language_code,
            week_starts_on,
            receipt_footer
        )
        VALUES (
            p_org,
            p_changes ->> 'language_code',
            (p_changes ->> 'week_starts_on')::SMALLINT,
            p_changes ->> 'receipt_footer'
        )

        ON CONFLICT (organization_id)

        DO UPDATE SET
            language_code = EXCLUDED.language_code,
            week_starts_on = EXCLUDED.week_starts_on,
            receipt_footer = EXCLUDED.receipt_footer;

    END IF;

    SELECT jsonb_build_object(
        'organization_id', p_org,
        'language_code', s.language_code,
        'week_starts_on', s.week_starts_on,
        'receipt_footer', s.receipt_footer
    )
    INTO v_result

    FROM tenancy.organization_settings AS s

    WHERE s.organization_id = p_org;

    RETURN COALESCE(
        v_result,
        jsonb_build_object(
            'organization_id', p_org,
            'language_code', 'en',
            'week_starts_on', 1,
            'receipt_footer', ''
        )
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_invite(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_data JSONB,
    p_digest TEXT,
    p_activation_digest TEXT,
    p_unusable_password TEXT,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_actor_role TEXT;
    v_email TEXT;
    v_role TEXT;
    v_scope TEXT;
    v_branches UUID[];
    v_previous_role TEXT;
    v_invitation UUID;
    v_activation_required BOOLEAN := FALSE;
BEGIN
    v_actor_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    v_email := lower(btrim(p_data ->> 'email'));
    v_role := p_data ->> 'role_code';
    v_scope := p_data ->> 'branch_scope';

    v_branches := ARRAY(
        SELECT value::UUID
        FROM jsonb_array_elements_text(
            p_data -> 'branch_ids'
        ) AS items(value)
    );

    IF NOT tenancy.can_manage_role(
        v_actor_role, v_role
    ) THEN
        RAISE EXCEPTION 'Invitation authority denied'
            USING ERRCODE = '42501';
    END IF;

    PERFORM tenancy.validate_branch_scope(
        p_org,
        v_role,
        v_scope,
        v_branches
    );

    -- Prevent replacement of a higher-authority
    -- invitation by a lower-authority administrator.

    SELECT role_code
    INTO v_previous_role

    FROM tenancy.employee_invitations

    WHERE organization_id = p_org
      AND email = v_email
      AND status = 'pending';

    IF FOUND AND NOT tenancy.can_manage_role(
        v_actor_role, v_previous_role
    ) THEN
        RAISE EXCEPTION 'Invitation authority denied'
            USING ERRCODE = '42501';
    END IF;

    UPDATE tenancy.employee_invitations

    SET status = 'cancelled',
        resolved_at = clock_timestamp()

    WHERE organization_id = p_org
      AND email = v_email
      AND status = 'pending';

    -- Serialize account provisioning for an email
    -- across simultaneous customer invitations.

    PERFORM pg_advisory_xact_lock(
        hashtextextended(
            'perodeai.invite:' || v_email,
            0
        )
    );

    IF NOT EXISTS (
        SELECT 1
        FROM identity.auth_users
        WHERE email = v_email
    ) THEN
        PERFORM identity.invite_account(
            v_email,
            NULL,
            p_unusable_password,
            p_activation_digest
        );

        v_activation_required := TRUE;
    END IF;

    INSERT INTO tenancy.employee_invitations (
        organization_id,
        invited_by,
        email,
        role_code,
        branch_scope,
        branch_ids,
        token_digest,
        expires_at
    )
    VALUES (
        p_org,
        p_actor,
        v_email,
        v_role,
        v_scope,
        v_branches,
        p_digest,
        clock_timestamp() + INTERVAL '72 hours'
    )
    RETURNING id INTO v_invitation;

    RETURN jsonb_build_object(
        'invitation_id', v_invitation,
        'activation_required', v_activation_required
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_accept_invitation(
    p_actor UUID,
    p_session_version UUID,
    p_digest TEXT,
    p_request UUID
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_org UUID;
    v_email TEXT;
    v_inviter_role TEXT;
    v_invitation tenancy.employee_invitations%ROWTYPE;
BEGIN
    SELECT organization_id
    INTO v_org

    FROM tenancy.employee_invitations

    WHERE token_digest = p_digest
      AND status = 'pending'
      AND expires_at > clock_timestamp();

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invitation unavailable'
            USING ERRCODE = '22023';
    END IF;

    PERFORM 1
    FROM tenancy.organizations
    WHERE id = v_org
      AND status = 'active'
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invitation unavailable'
            USING ERRCODE = '22023';
    END IF;

    v_email := tenancy.require_customer_actor(
        p_actor,
        p_session_version,
        p_request
    );

    -- Recheck and lock after serializing the tenant.

    SELECT *
    INTO v_invitation

    FROM tenancy.employee_invitations

    WHERE token_digest = p_digest
      AND organization_id = v_org
      AND status = 'pending'
      AND expires_at > clock_timestamp()

    FOR UPDATE;

    IF NOT FOUND
       OR v_invitation.email IS DISTINCT FROM v_email
    THEN
        RAISE EXCEPTION 'Invitation unavailable'
            USING ERRCODE = '22023';
    END IF;

    -- Ensure that the invitation issuer still has
    -- authority to grant the proposed membership.

    SELECT m.role_code
    INTO v_inviter_role

    FROM tenancy.memberships AS m

    JOIN identity.auth_users AS u
        ON u.principal_id = m.principal_id

    JOIN identity.principals AS p
        ON p.id = m.principal_id

    WHERE m.organization_id = v_org
      AND m.principal_id = v_invitation.invited_by
      AND m.status = 'active'
      AND u.is_active
      AND u.email_verified_at IS NOT NULL
      AND p.status = 'active'

    FOR SHARE OF m, u, p;

    IF NOT FOUND OR NOT tenancy.can_manage_role(
        v_inviter_role,
        v_invitation.role_code
    ) THEN
        RAISE EXCEPTION 'Invitation unavailable'
            USING ERRCODE = '22023';
    END IF;

    PERFORM tenancy.validate_branch_scope(
        v_org,
        v_invitation.role_code,
        v_invitation.branch_scope,
        v_invitation.branch_ids
    );

    -- Do not silently replace or reactivate an
    -- existing organizational membership.

    IF EXISTS (
        SELECT 1
        FROM tenancy.memberships

        WHERE organization_id = v_org
          AND principal_id = p_actor
    ) THEN
        RAISE EXCEPTION 'Membership already exists'
            USING ERRCODE = '23505';
    END IF;

    PERFORM tenancy.add_member(
        v_org,
        p_actor,
        v_invitation.role_code,
        v_invitation.branch_scope
    );

    INSERT INTO tenancy.branch_assignments (
        organization_id,
        principal_id,
        branch_id
    )
    SELECT
        v_org,
        p_actor,
        branch_id

    FROM unnest(
        v_invitation.branch_ids
    ) AS branches(branch_id);

    UPDATE tenancy.employee_invitations

    SET status = 'accepted',
        accepted_by = p_actor,
        resolved_at = clock_timestamp()

    WHERE id = v_invitation.id;

    RETURN v_org;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_cancel_invitation(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_invitation UUID,
    p_request UUID
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_actor_role TEXT;
    v_invited_role TEXT;
BEGIN
    v_actor_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    SELECT role_code
    INTO v_invited_role

    FROM tenancy.employee_invitations

    WHERE id = p_invitation
      AND organization_id = p_org
      AND status = 'pending'

    FOR UPDATE;

    IF NOT FOUND OR NOT tenancy.can_manage_role(
        v_actor_role,
        v_invited_role
    ) THEN
        RAISE EXCEPTION 'Invitation access denied'
            USING ERRCODE = '42501';
    END IF;

    UPDATE tenancy.employee_invitations

    SET status = 'cancelled',
        resolved_at = clock_timestamp()

    WHERE id = p_invitation;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_manage_member(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_target UUID,
    p_data JSONB,
    p_request UUID
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_actor_role TEXT;
    v_old_role TEXT;
    v_new_role TEXT;
    v_status TEXT;
    v_scope TEXT;
    v_branches UUID[];
BEGIN
    v_actor_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    IF p_target = p_actor THEN
        RAISE EXCEPTION 'Self-administration denied'
            USING ERRCODE = '42501';
    END IF;

    SELECT role_code
    INTO v_old_role

    FROM tenancy.memberships

    WHERE organization_id = p_org
      AND principal_id = p_target

    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Membership access denied'
            USING ERRCODE = '42501';
    END IF;

    v_new_role := p_data ->> 'role_code';
    v_status := p_data ->> 'status';
    v_scope := p_data ->> 'branch_scope';

    v_branches := ARRAY(
        SELECT value::UUID
        FROM jsonb_array_elements_text(
            p_data -> 'branch_ids'
        ) AS items(value)
    );

    IF NOT tenancy.can_manage_role(
        v_actor_role, v_old_role
    ) OR NOT tenancy.can_manage_role(
        v_actor_role, v_new_role
    ) THEN
        RAISE EXCEPTION 'Membership authority denied'
            USING ERRCODE = '42501';
    END IF;

    IF v_status IS NULL
       OR v_status NOT IN ('active', 'revoked')
    THEN
        RAISE EXCEPTION 'Invalid membership status'
            USING ERRCODE = '22023';
    END IF;

    IF v_status = 'revoked'
       AND cardinality(v_branches) <> 0
    THEN
        RAISE EXCEPTION 'Revoked membership cannot retain branches'
            USING ERRCODE = '22023';
    END IF;

    IF v_status = 'active'
       AND NOT EXISTS (
           SELECT 1
           FROM identity.auth_users AS u

           JOIN identity.principals AS p
               ON p.id = u.principal_id

           WHERE u.principal_id = p_target
             AND u.is_active
             AND u.email_verified_at IS NOT NULL
             AND p.status = 'active'
       )
    THEN
        RAISE EXCEPTION 'Account unavailable'
            USING ERRCODE = '22023';
    END IF;

    PERFORM tenancy.validate_branch_scope(
        p_org,
        v_new_role,
        v_scope,
        v_branches
    );

    UPDATE tenancy.memberships

    SET role_code = v_new_role,
        status = v_status,
        branch_scope = v_scope

    WHERE organization_id = p_org
      AND principal_id = p_target;

    DELETE FROM tenancy.branch_assignments

    WHERE organization_id = p_org
      AND principal_id = p_target;

    IF v_status = 'active' THEN
        INSERT INTO tenancy.branch_assignments (
            organization_id,
            principal_id,
            branch_id
        )
        SELECT
            p_org,
            p_target,
            branch_id

        FROM unnest(v_branches)
        AS branches(branch_id);
    END IF;

    -- Remove outstanding invitations issued by
    -- a revoked or demoted organizational member.

    UPDATE tenancy.employee_invitations

    SET status = 'cancelled',
        resolved_at = clock_timestamp()

    WHERE organization_id = p_org
      AND invited_by = p_target
      AND status = 'pending'

      AND (
          v_status = 'revoked'
          OR NOT tenancy.can_manage_role(
              v_new_role,
              role_code
          )
      );

    -- Invalidate transfers involving a recipient
    -- who is no longer an eligible administrator.

    UPDATE tenancy.ownership_transfers

    SET status = 'cancelled',
        resolved_at = clock_timestamp()

    WHERE organization_id = p_org
      AND to_principal_id = p_target
      AND status = 'pending'

      AND (
          v_status <> 'active'
          OR v_new_role <> 'admin'
      );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_transfer_ownership(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_action TEXT,
    p_target UUID,
    p_transfer UUID,
    p_request UUID
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
    v_id UUID;
    v_transfer tenancy.ownership_transfers%ROWTYPE;
BEGIN
    v_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    IF p_action = 'request' THEN

        IF v_role <> 'owner'
           OR p_target IS NULL
           OR p_target = p_actor
        THEN
            RAISE EXCEPTION 'Ownership authority denied'
                USING ERRCODE = '42501';
        END IF;

        PERFORM 1

        FROM tenancy.memberships AS m

        JOIN identity.auth_users AS u
            ON u.principal_id = m.principal_id

        JOIN identity.principals AS p
            ON p.id = m.principal_id

        WHERE m.organization_id = p_org
          AND m.principal_id = p_target
          AND m.role_code = 'admin'
          AND m.status = 'active'
          AND u.is_active
          AND u.email_verified_at IS NOT NULL
          AND p.status = 'active'

        FOR SHARE OF m, u, p;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Recipient unavailable'
                USING ERRCODE = '22023';
        END IF;

        -- An expired transfer must not prevent
        -- the owner from requesting another.

        UPDATE tenancy.ownership_transfers

        SET status = 'cancelled',
            resolved_at = clock_timestamp()

        WHERE organization_id = p_org
          AND status = 'pending'
          AND expires_at <= clock_timestamp();

        INSERT INTO tenancy.ownership_transfers (
            organization_id,
            from_principal_id,
            to_principal_id,
            expires_at
        )
        VALUES (
            p_org,
            p_actor,
            p_target,
            clock_timestamp() + INTERVAL '24 hours'
        )
        RETURNING id INTO v_id;

        RETURN v_id;

    END IF;


    IF p_action IS NULL
       OR p_action NOT IN ('accept', 'cancel')
    THEN
        RAISE EXCEPTION 'Invalid ownership operation'
            USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_transfer

    FROM tenancy.ownership_transfers

    WHERE id = p_transfer
      AND organization_id = p_org
      AND status = 'pending'

    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Ownership transfer unavailable'
            USING ERRCODE = '42501';
    END IF;


    IF p_action = 'cancel' THEN

        IF NOT (
            (
                v_role = 'owner'
                AND p_actor = v_transfer.from_principal_id
            )
            OR
            p_actor = v_transfer.to_principal_id
        ) THEN
            RAISE EXCEPTION 'Ownership authority denied'
                USING ERRCODE = '42501';
        END IF;

        UPDATE tenancy.ownership_transfers

        SET status = 'cancelled',
            resolved_at = clock_timestamp()

        WHERE id = p_transfer;

        RETURN p_transfer;

    END IF;


    -- The designated recipient must still be
    -- an active administrator.

    IF p_actor <> v_transfer.to_principal_id
       OR v_role <> 'admin'
       OR v_transfer.expires_at <= clock_timestamp()
    THEN
        RAISE EXCEPTION 'Ownership authority denied'
            USING ERRCODE = '42501';
    END IF;

    -- The original owner must still be eligible.

    PERFORM 1

    FROM tenancy.memberships AS m

    JOIN identity.auth_users AS u
        ON u.principal_id = m.principal_id

    JOIN identity.principals AS p
        ON p.id = m.principal_id

    WHERE m.organization_id = p_org

      AND m.principal_id =
          v_transfer.from_principal_id

      AND m.role_code = 'owner'
      AND m.status = 'active'
      AND u.is_active
      AND u.email_verified_at IS NOT NULL
      AND p.status = 'active'

    FOR UPDATE OF m;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Original owner unavailable'
            USING ERRCODE = '42501';
    END IF;

    -- Demote before promoting to satisfy the
    -- partial unique ownership index.

    UPDATE tenancy.memberships

    SET role_code = 'admin',
        branch_scope = 'all'

    WHERE organization_id = p_org

      AND principal_id =
          v_transfer.from_principal_id;


    UPDATE tenancy.memberships

    SET role_code = 'owner',
        branch_scope = 'all'

    WHERE organization_id = p_org
      AND principal_id = p_actor;


    -- Invitations issued by the former owner
    -- must not retain authority they no longer hold.

    UPDATE tenancy.employee_invitations

    SET status = 'cancelled',
        resolved_at = clock_timestamp()

    WHERE organization_id = p_org

      AND invited_by =
          v_transfer.from_principal_id

      AND role_code = 'admin'
      AND status = 'pending';


    UPDATE tenancy.ownership_transfers

    SET status = 'accepted',
        resolved_at = clock_timestamp()

    WHERE id = p_transfer;

    RETURN p_transfer;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.customer_admin_read(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_resource TEXT,
    p_limit INTEGER,
    p_offset INTEGER,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
    v_result JSONB;
BEGIN
    v_role := tenancy.require_customer_org_role(
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    IF v_role NOT IN ('owner', 'admin') THEN
        RAISE EXCEPTION 'Administrative access denied'
            USING ERRCODE = '42501';
    END IF;

    IF p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 100
       OR p_offset IS NULL
       OR p_offset NOT BETWEEN 0 AND 100000
    THEN
        RAISE EXCEPTION 'Invalid pagination'
            USING ERRCODE = '22023';
    END IF;


    IF p_resource = 'members' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.principal_id
        )
        INTO v_result

        FROM (
            SELECT
                m.principal_id,
                u.email,
                m.role_code,
                m.status,
                m.branch_scope,
                m.created_at,

                COALESCE(
                    (
                        SELECT jsonb_agg(
                            ba.branch_id
                            ORDER BY ba.branch_id
                        )

                        FROM tenancy.branch_assignments AS ba

                        WHERE ba.organization_id =
                            m.organization_id

                          AND ba.principal_id =
                            m.principal_id
                    ),
                    '[]'::JSONB
                ) AS branch_ids

            FROM tenancy.memberships AS m

            LEFT JOIN identity.auth_users AS u
                ON u.principal_id = m.principal_id

            WHERE m.organization_id = p_org

            ORDER BY m.principal_id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    ELSIF p_resource = 'invitations' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.created_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                i.id,
                i.email,
                i.role_code,
                i.branch_scope,
                i.branch_ids,
                i.invited_by,

                CASE
                    WHEN i.status = 'pending'
                     AND i.expires_at <= clock_timestamp()
                    THEN 'expired'
                    ELSE i.status
                END AS status,

                i.created_at,
                i.expires_at,
                i.resolved_at

            FROM tenancy.employee_invitations AS i

            WHERE i.organization_id = p_org

            ORDER BY i.created_at DESC, i.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    ELSIF p_resource = 'transfers' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.created_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                t.id,
                t.from_principal_id,
                t.to_principal_id,

                CASE
                    WHEN t.status = 'pending'
                     AND t.expires_at <= clock_timestamp()
                    THEN 'expired'
                    ELSE t.status
                END AS status,

                t.created_at,
                t.expires_at,
                t.resolved_at

            FROM tenancy.ownership_transfers AS t

            WHERE t.organization_id = p_org

            ORDER BY t.created_at DESC, t.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    ELSIF p_resource = 'events' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.occurred_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                e.id,
                e.actor_principal_id,
                e.request_id,
                e.event,
                e.entity_id,
                e.details,
                e.occurred_at

            FROM governance.organization_events AS e

            WHERE e.organization_id = p_org

            ORDER BY e.occurred_at DESC, e.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;

    ELSE

        RAISE EXCEPTION 'Unsupported resource'
            USING ERRCODE = '22023';

    END IF;

    RETURN COALESCE(
        v_result,
        '[]'::JSONB
    );
END;
$function$;
"""

SQL += r"""
-- Expose only customer-facing entry points.

GRANT EXECUTE ON FUNCTION
    tenancy.customer_onboard(
        UUID, UUID, UUID, JSONB, UUID
    ),

    tenancy.customer_settings(
        UUID, UUID, UUID, JSONB, UUID
    ),

    tenancy.customer_invite(
        UUID, UUID, UUID, JSONB,
        TEXT, TEXT, TEXT, UUID
    ),

    tenancy.customer_accept_invitation(
        UUID, UUID, TEXT, UUID
    ),

    tenancy.customer_cancel_invitation(
        UUID, UUID, UUID, UUID, UUID
    ),

    tenancy.customer_manage_member(
        UUID, UUID, UUID, UUID, JSONB, UUID
    ),

    tenancy.customer_transfer_ownership(
        UUID, UUID, UUID, TEXT, UUID, UUID, UUID
    ),

    tenancy.customer_admin_read(
        UUID, UUID, UUID, TEXT,
        INTEGER, INTEGER, UUID
    )

TO perodeai_app;


-- Internal helpers must not be independently
-- executable by ordinary application roles.

REVOKE ALL ON FUNCTION
    tenancy.require_customer_actor(
        UUID, UUID, UUID
    ),

    tenancy.require_customer_org_role(
        UUID, UUID, UUID, UUID
    ),

    tenancy.can_manage_role(
        TEXT, TEXT
    ),

    tenancy.validate_branch_scope(
        UUID, TEXT, TEXT, UUID[]
    ),

    governance.capture_organization_change()

FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA tenancy, governance
FROM PUBLIC;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("tenancy", "0001_initial"),
        ("accounts", "0004_auth_security"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
