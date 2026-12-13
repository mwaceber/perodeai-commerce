from django.db import migrations

SQL = r"""
CREATE TABLE identity.auth_tokens (
    token_digest TEXT PRIMARY KEY
        CHECK (token_digest ~ '^[0-9a-f]{64}$'),

    principal_id UUID NOT NULL
        REFERENCES identity.auth_users(principal_id),

    purpose TEXT NOT NULL
        CHECK (purpose IN ('activation', 'reset')),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    expires_at TIMESTAMPTZ NOT NULL,

    UNIQUE (principal_id, purpose),

    CHECK (expires_at > created_at)
);

CREATE INDEX auth_tokens_expiry_idx
ON identity.auth_tokens (expires_at);


CREATE TABLE identity.auth_rate_windows (
    bucket TEXT NOT NULL
        CHECK (bucket ~ '^[0-9a-f]{64}$'),

    window_start BIGINT NOT NULL,

    hits INTEGER NOT NULL
        CHECK (hits > 0),

    PRIMARY KEY (bucket, window_start)
);

CREATE INDEX auth_rate_windows_start_idx
ON identity.auth_rate_windows (window_start);


CREATE TABLE governance.auth_events (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    principal_id UUID,

    request_id UUID,

    event TEXT NOT NULL CHECK (
        event IN (
            'account.invited',
            'account.activated',
            'account.disabled',
            'account.enabled',
            'login.success',
            'login.failed',
            'logout',
            'password.reset_requested',
            'password.reset_completed',
            'password.changed',
            'auth.rate_limited'
        )
    ),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW()
);

CREATE INDEX auth_events_principal_time_idx
ON governance.auth_events (
    principal_id,
    occurred_at DESC
);

CREATE INDEX auth_events_time_idx
ON governance.auth_events (occurred_at);


ALTER TABLE identity.auth_users
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE identity.auth_users
    FORCE ROW LEVEL SECURITY;

CREATE POLICY auth_users_owner_access
ON identity.auth_users
FOR ALL
TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);
"""

SQL += r"""
CREATE FUNCTION governance.record_auth_event(
    p_event TEXT,
    p_principal_id UUID,
    p_request_id UUID
)
RETURNS VOID
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    INSERT INTO governance.auth_events (
        event,
        principal_id,
        request_id
    )
    VALUES (
        p_event,
        p_principal_id,
        p_request_id
    );
$function$;


CREATE FUNCTION identity.auth_runtime_event(
    p_event TEXT,
    p_principal_id UUID,
    p_request_id UUID
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_event NOT IN (
        'login.failed',
        'logout',
        'auth.rate_limited'
    ) THEN
        RAISE EXCEPTION 'Unsupported runtime event'
            USING ERRCODE = '22023';
    END IF;

    PERFORM governance.record_auth_event(
        p_event,
        p_principal_id,
        p_request_id
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.invite_account(
    p_email TEXT,
    p_principal_id UUID,
    p_unusable_password TEXT,
    p_token_digest TEXT
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_id UUID;
    v_verified_at TIMESTAMPTZ;
BEGIN
    IF p_email IS NULL
       OR p_email <> lower(btrim(p_email))
       OR char_length(p_email) NOT BETWEEN 3 AND 254
       OR p_unusable_password IS NULL
       OR left(p_unusable_password, 1) <> '!'
    THEN
        RAISE EXCEPTION 'Invalid account invitation'
            USING ERRCODE = '22023';
    END IF;

    SELECT
        u.principal_id,
        u.email_verified_at
    INTO v_id, v_verified_at

    FROM identity.auth_users AS u

    WHERE u.email = p_email

    FOR UPDATE;

    IF FOUND THEN

        IF v_verified_at IS NOT NULL THEN
            RAISE EXCEPTION 'Account already activated'
                USING ERRCODE = '22023';
        END IF;

        IF p_principal_id IS NOT NULL
           AND p_principal_id <> v_id
        THEN
            RAISE EXCEPTION 'Identity mismatch'
                USING ERRCODE = '22023';
        END IF;

    ELSE

        v_id := COALESCE(
            p_principal_id,
            gen_random_uuid()
        );

        IF p_principal_id IS NULL THEN
            PERFORM identity.register_principal(v_id);
        END IF;

        INSERT INTO identity.auth_users (
            principal_id,
            email,
            password,
            is_active,
            email_verified_at,
            session_version,
            created_at,
            updated_at
        )
        VALUES (
            v_id,
            p_email,
            p_unusable_password,
            FALSE,
            NULL,
            gen_random_uuid(),
            NOW(),
            NOW()
        );

    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM identity.principals
        WHERE id = v_id
          AND status = 'active'
    ) THEN
        RAISE EXCEPTION 'Identity unavailable'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO identity.auth_tokens (
        token_digest,
        principal_id,
        purpose,
        created_at,
        expires_at
    )
    VALUES (
        p_token_digest,
        v_id,
        'activation',
        NOW(),
        NOW() + INTERVAL '24 hours'
    )
    ON CONFLICT (principal_id, purpose)
    DO UPDATE SET
        token_digest = EXCLUDED.token_digest,
        created_at = EXCLUDED.created_at,
        expires_at = EXCLUDED.expires_at;

    PERFORM governance.record_auth_event(
        'account.invited',
        v_id,
        NULL
    );

    RETURN v_id;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.auth_lookup(
    p_email TEXT,
    p_principal_id UUID
)
RETURNS TABLE (
    principal_id UUID,
    email TEXT,
    password TEXT,
    is_active BOOLEAN,
    email_verified_at TIMESTAMPTZ,
    session_version UUID,
    last_login TIMESTAMPTZ
)
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT
        u.principal_id,
        u.email::TEXT,
        u.password::TEXT,
        u.is_active,
        u.email_verified_at,
        u.session_version,
        u.last_login

    FROM identity.auth_users AS u

    JOIN identity.principals AS p
        ON p.id = u.principal_id

    WHERE u.is_active
      AND u.email_verified_at IS NOT NULL
      AND p.status = 'active'

      AND (
          (
              p_email IS NOT NULL
              AND p_principal_id IS NULL
              AND u.email = p_email
          )
          OR
          (
              p_email IS NULL
              AND p_principal_id IS NOT NULL
              AND u.principal_id = p_principal_id
          )
      );
$function$;


CREATE FUNCTION identity.record_successful_login(
    p_principal_id UUID,
    p_session_version UUID,
    p_request_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    UPDATE identity.auth_users AS u

    SET last_login = NOW(),
        updated_at = NOW()

    WHERE u.principal_id = p_principal_id
      AND u.session_version = p_session_version
      AND u.is_active
      AND u.email_verified_at IS NOT NULL

      AND EXISTS (
          SELECT 1
          FROM identity.principals AS p
          WHERE p.id = u.principal_id
            AND p.status = 'active'
      );

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    PERFORM governance.record_auth_event(
        'login.success',
        p_principal_id,
        p_request_id
    );

    RETURN TRUE;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.issue_password_reset(
    p_email TEXT,
    p_token_digest TEXT,
    p_request_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_id UUID;
BEGIN
    SELECT u.principal_id

    INTO v_id

    FROM identity.auth_users AS u

    JOIN identity.principals AS p
        ON p.id = u.principal_id

    WHERE u.email = p_email
      AND u.is_active
      AND u.email_verified_at IS NOT NULL
      AND p.status = 'active'

    FOR UPDATE OF u;

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    INSERT INTO identity.auth_tokens (
        token_digest,
        principal_id,
        purpose,
        created_at,
        expires_at
    )
    VALUES (
        p_token_digest,
        v_id,
        'reset',
        NOW(),
        NOW() + INTERVAL '30 minutes'
    )
    ON CONFLICT (principal_id, purpose)
    DO UPDATE SET
        token_digest = EXCLUDED.token_digest,
        created_at = EXCLUDED.created_at,
        expires_at = EXCLUDED.expires_at;

    PERFORM governance.record_auth_event(
        'password.reset_requested',
        v_id,
        p_request_id
    );

    RETURN TRUE;
END;
$function$;


CREATE FUNCTION identity.auth_token_email(
    p_digest TEXT,
    p_purpose TEXT
)
RETURNS TEXT
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT u.email::TEXT

    FROM identity.auth_tokens AS t

    JOIN identity.auth_users AS u
        ON u.principal_id = t.principal_id

    WHERE t.token_digest = p_digest
      AND t.purpose = p_purpose
      AND t.expires_at > statement_timestamp();
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.complete_auth_token(
    p_digest TEXT,
    p_purpose TEXT,
    p_new_hash TEXT,
    p_request_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_id UUID;
    v_active BOOLEAN;
    v_verified_at TIMESTAMPTZ;
BEGIN
    IF p_purpose IS NULL
       OR p_purpose NOT IN ('activation', 'reset')
       OR p_new_hash IS NULL
       OR p_new_hash NOT LIKE 'argon2$argon2id$%'
    THEN
        RAISE EXCEPTION 'Invalid credential operation'
            USING ERRCODE = '22023';
    END IF;

    SELECT t.principal_id
    INTO v_id

    FROM identity.auth_tokens AS t

    WHERE t.token_digest = p_digest
      AND t.purpose = p_purpose
      AND t.expires_at > clock_timestamp();

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    -- Serialize credential changes for this account.

    SELECT
        u.is_active,
        u.email_verified_at

    INTO v_active, v_verified_at

    FROM identity.auth_users AS u

    JOIN identity.principals AS p
        ON p.id = u.principal_id

    WHERE u.principal_id = v_id
      AND p.status = 'active'

    FOR UPDATE OF u;

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    -- Recheck token validity after acquiring the lock.

    IF NOT EXISTS (
        SELECT 1
        FROM identity.auth_tokens AS t
        WHERE t.principal_id = v_id
          AND t.token_digest = p_digest
          AND t.purpose = p_purpose
          AND t.expires_at > clock_timestamp()
    ) THEN
        RETURN FALSE;
    END IF;

    IF p_purpose = 'activation' THEN

        IF v_verified_at IS NOT NULL THEN
            RETURN FALSE;
        END IF;

    ELSIF NOT v_active OR v_verified_at IS NULL THEN

        RETURN FALSE;

    END IF;

    UPDATE identity.auth_users

    SET password = p_new_hash,

        email_verified_at = COALESCE(
            email_verified_at,
            NOW()
        ),

        is_active = TRUE,

        session_version = gen_random_uuid(),

        updated_at = NOW()

    WHERE principal_id = v_id;

    -- Consume this token and invalidate any other
    -- outstanding credential tokens for the account.

    DELETE FROM identity.auth_tokens
    WHERE principal_id = v_id;

    PERFORM governance.record_auth_event(
        CASE
            WHEN p_purpose = 'activation'
            THEN 'account.activated'
            ELSE 'password.reset_completed'
        END,
        v_id,
        p_request_id
    );

    RETURN TRUE;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.change_account_password(
    p_principal_id UUID,
    p_expected_version UUID,
    p_expected_hash TEXT,
    p_new_hash TEXT,
    p_request_id UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_new_hash IS NULL
       OR p_new_hash NOT LIKE 'argon2$argon2id$%'
    THEN
        RAISE EXCEPTION 'Unsupported password hash'
            USING ERRCODE = '22023';
    END IF;

    UPDATE identity.auth_users AS u

    SET password = p_new_hash,
        session_version = gen_random_uuid(),
        updated_at = NOW()

    WHERE u.principal_id = p_principal_id
      AND u.session_version = p_expected_version
      AND u.password = p_expected_hash
      AND u.is_active
      AND u.email_verified_at IS NOT NULL

      AND EXISTS (
          SELECT 1
          FROM identity.principals AS p
          WHERE p.id = u.principal_id
            AND p.status = 'active'
      );

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    DELETE FROM identity.auth_tokens
    WHERE principal_id = p_principal_id;

    PERFORM governance.record_auth_event(
        'password.changed',
        p_principal_id,
        p_request_id
    );

    RETURN TRUE;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.set_account_enabled(
    p_principal_id UUID,
    p_enabled BOOLEAN
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_enabled IS NULL THEN
        RAISE EXCEPTION 'Account status required'
            USING ERRCODE = '22023';
    END IF;

    UPDATE identity.auth_users

    SET is_active = p_enabled,
        session_version = gen_random_uuid(),
        updated_at = NOW()

    WHERE principal_id = p_principal_id
      AND email_verified_at IS NOT NULL
      AND is_active IS DISTINCT FROM p_enabled;

    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    DELETE FROM identity.auth_tokens
    WHERE principal_id = p_principal_id;

    PERFORM governance.record_auth_event(
        CASE
            WHEN p_enabled
            THEN 'account.enabled'
            ELSE 'account.disabled'
        END,
        p_principal_id,
        NULL
    );

    RETURN TRUE;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.auth_rate_hit(
    p_bucket TEXT,
    p_window_seconds INTEGER,
    p_limit INTEGER
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_window BIGINT;
    v_hits INTEGER;
BEGIN
    IF p_window_seconds IS NULL
       OR p_window_seconds NOT IN (900, 3600)
       OR p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 1000
    THEN
        RAISE EXCEPTION 'Invalid rate-limit policy'
            USING ERRCODE = '22023';
    END IF;

    v_window := (
        floor(
            extract(epoch FROM clock_timestamp())
            / p_window_seconds
        )::BIGINT * p_window_seconds
    );

    INSERT INTO identity.auth_rate_windows (
        bucket,
        window_start,
        hits
    )
    VALUES (
        p_bucket,
        v_window,
        1
    )

    ON CONFLICT (bucket, window_start)

    DO UPDATE SET hits = LEAST(
        identity.auth_rate_windows.hits + 1,
        1000000
    )

    RETURNING hits INTO v_hits;

    RETURN v_hits <= p_limit;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION tenancy.list_my_organizations(
    p_principal_id UUID
)
RETURNS TABLE (
    organization_id UUID,
    slug TEXT,
    display_name TEXT,
    role_code TEXT,
    branch_scope TEXT
)
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT
        o.id,
        o.slug,
        o.display_name,
        m.role_code,
        m.branch_scope

    FROM tenancy.memberships AS m

    JOIN tenancy.organizations AS o
        ON o.id = m.organization_id

    JOIN identity.principals AS p
        ON p.id = m.principal_id

    JOIN identity.auth_users AS u
        ON u.principal_id = p.id

    WHERE m.principal_id = p_principal_id
      AND m.status = 'active'
      AND o.status = 'active'
      AND p.status = 'active'
      AND u.is_active
      AND u.email_verified_at IS NOT NULL

    ORDER BY o.display_name, o.id;
$function$;
"""

SQL += r"""
CREATE FUNCTION identity.cleanup_auth_state()
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    DELETE FROM identity.auth_tokens
    WHERE expires_at <= clock_timestamp();

    DELETE FROM identity.auth_rate_windows
    WHERE window_start <
        extract(
            epoch FROM clock_timestamp()
            - INTERVAL '2 hours'
        )::BIGINT;
END;
$function$;
"""

SQL += r"""
REVOKE ALL ON TABLE
    identity.auth_users,
    identity.auth_tokens,
    identity.auth_rate_windows,
    governance.auth_events
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


-- Django's existing session backend requires CRUD.

GRANT SELECT, INSERT, UPDATE, DELETE
ON TABLE platform.django_session
TO perodeai_app;


-- Ordinary authentication runtime.

GRANT EXECUTE ON FUNCTION
    identity.auth_lookup(TEXT, UUID),

    identity.record_successful_login(
        UUID, UUID, UUID
    ),

    identity.issue_password_reset(
        TEXT, TEXT, UUID
    ),

    identity.auth_token_email(
        TEXT, TEXT
    ),

    identity.complete_auth_token(
        TEXT, TEXT, TEXT, UUID
    ),

    identity.change_account_password(
        UUID, UUID, TEXT, TEXT, UUID
    ),

    identity.auth_rate_hit(
        TEXT, INTEGER, INTEGER
    ),

    identity.auth_runtime_event(
        TEXT, UUID, UUID
    ),

    tenancy.list_my_organizations(UUID)

TO perodeai_app;


-- Restricted operational account management.

GRANT EXECUTE ON FUNCTION
    identity.invite_account(
        TEXT, UUID, TEXT, TEXT
    ),

    identity.set_account_enabled(
        UUID, BOOLEAN
    ),

    identity.cleanup_auth_state()

TO perodeai_tenant_operator;


-- Explicitly preserve default-deny function access.

REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA identity, tenancy, governance
FROM PUBLIC;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_account_lifecycle"),
        ("sessions", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
