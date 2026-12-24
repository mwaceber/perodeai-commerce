from django.db import migrations

SQL = r"""
CREATE TABLE identity.auth_factors (
    principal_id uuid PRIMARY KEY REFERENCES identity.auth_users(principal_id),
    encrypted_seed text NOT NULL,
    last_counter bigint NOT NULL CHECK (last_counter >= 0),
    recovery_hashes text[] NOT NULL CHECK (cardinality(recovery_hashes) <= 10),
    enrolled_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE governance.factor_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    principal_id uuid NOT NULL REFERENCES identity.principals(id),
    event text NOT NULL CHECK (event IN ('enrolled','replaced','verified','recovered')),
    request_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX factor_events_actor_time ON governance.factor_events(principal_id,occurred_at);
ALTER TABLE identity.auth_factors ENABLE ROW LEVEL SECURITY;
ALTER TABLE identity.auth_factors FORCE ROW LEVEL SECURITY;
ALTER TABLE governance.factor_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE governance.factor_events FORCE ROW LEVEL SECURITY;
CREATE POLICY factor_owner ON identity.auth_factors TO perodeai_owner USING(true) WITH CHECK(true);
CREATE POLICY factor_append ON governance.factor_events FOR INSERT TO perodeai_owner WITH CHECK(true);
CREATE POLICY factor_read ON governance.factor_events FOR SELECT TO perodeai_owner USING(true);
REVOKE ALL ON identity.auth_factors,governance.factor_events
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION identity.factor_state(actor uuid, ver uuid)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
    SELECT f.encrypted_seed FROM identity.auth_factors f
    JOIN identity.auth_lookup(NULL,actor) u ON u.principal_id=f.principal_id
    WHERE u.session_version=ver
$$;

-- Serialize all attempts on the account row, including concurrent password
-- changes. A replacement invalidates any pending challenge for the old version.
CREATE FUNCTION identity.factor_commit(actor uuid, ver uuid, request uuid,
    step bigint, recovery text, seed text, hashes text[], replacing boolean)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE outcome text; new_version uuid := ver;
BEGIN
    PERFORM 1 FROM identity.auth_users u JOIN identity.principals p ON u.principal_id=p.id
        WHERE u.principal_id=actor AND u.session_version=ver AND u.is_active
        AND u.email_verified_at IS NOT NULL AND p.status='active' FOR UPDATE OF u;
    IF NOT FOUND THEN RETURN NULL; END IF;
    IF seed IS NOT NULL THEN
        IF step IS NULL OR cardinality(hashes) IS DISTINCT FROM 10
            OR recovery IS NOT NULL OR replacing IS NULL THEN RETURN NULL; END IF;
        IF replacing THEN
            UPDATE identity.auth_factors SET encrypted_seed=seed,last_counter=step,
                recovery_hashes=hashes,enrolled_at=clock_timestamp() WHERE principal_id=actor;
            outcome := 'replaced';
        ELSE
            INSERT INTO identity.auth_factors(principal_id,encrypted_seed,last_counter,recovery_hashes)
            VALUES(actor,seed,step,hashes) ON CONFLICT DO NOTHING;
            outcome := 'enrolled';
        END IF;
        IF NOT FOUND THEN RETURN NULL; END IF;
    ELSIF step IS NOT NULL AND recovery IS NULL THEN
        UPDATE identity.auth_factors SET last_counter=step
            WHERE principal_id=actor AND last_counter<step;
        IF NOT FOUND THEN RETURN NULL; END IF;
        outcome := 'verified';
    ELSIF recovery IS NOT NULL AND step IS NULL THEN
        UPDATE identity.auth_factors SET recovery_hashes=array_remove(recovery_hashes,recovery)
            WHERE principal_id=actor AND recovery=ANY(recovery_hashes);
        IF NOT FOUND THEN RETURN NULL; END IF;
        outcome := 'recovered';
    ELSE RETURN NULL;
    END IF;
    IF outcome <> 'verified' THEN
        UPDATE identity.auth_users SET session_version=gen_random_uuid(),updated_at=now()
            WHERE principal_id=actor RETURNING session_version INTO new_version;
        DELETE FROM identity.auth_tokens WHERE principal_id=actor;
    END IF;
    INSERT INTO governance.factor_events(principal_id,event,request_id) VALUES(actor,outcome,request);
    RETURN new_version;
END $$;
REVOKE ALL ON FUNCTION identity.factor_state(uuid,uuid),
    identity.factor_commit(uuid,uuid,uuid,bigint,text,text,text[],boolean)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION identity.factor_state(uuid,uuid),
    identity.factor_commit(uuid,uuid,uuid,bigint,text,text,text[],boolean) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("accounts", "0004_auth_security")]
    operations = [migrations.RunSQL(SQL)]
