from django.db import migrations

SQL = r"""
-- Never persist review excerpts or join feedback to the loyalty directory.
ALTER TABLE analytics.review_topics
    ADD COLUMN language text NOT NULL DEFAULT 'unknown' CHECK(language IN ('en','sw','mixed','unknown')),
    ADD COLUMN signals smallint CHECK(signals BETWEEN 0 AND 7);

CREATE TABLE analytics.review_decisions (
    organization_id uuid NOT NULL,
    event_id uuid NOT NULL,
    revision integer NOT NULL CHECK(revision>0),
    classification text NOT NULL CHECK(classification IN ('positive','negative','uncertain')),
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    command_id uuid NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(organization_id,event_id,revision),
    UNIQUE(organization_id,command_id),
    FOREIGN KEY(organization_id,event_id) REFERENCES analytics.review_topics(organization_id,event_id)
);
ALTER TABLE analytics.review_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE analytics.review_decisions FORCE ROW LEVEL SECURITY;
CREATE POLICY decisions_owner ON analytics.review_decisions TO perodeai_owner USING(true) WITH CHECK(true);
REVOKE ALL ON analytics.review_decisions FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON analytics.review_decisions
    FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();

CREATE FUNCTION analytics.record_signals(actor uuid,ver uuid,org uuid,request uuid,k uuid,data jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    -- Language belongs to the idempotent input. Derived flags do not.
    result:=analytics.record_feedback(actor,ver,org,request,k,data-'signals');
    IF data->>'kind'='review' AND (result->>'replayed')::boolean IS FALSE THEN
        UPDATE analytics.review_topics SET language=coalesce(data->>'language','unknown'),
            signals=(data->>'signals')::smallint WHERE organization_id=org AND event_id=k;
    END IF;
    RETURN result;
END $$;

CREATE FUNCTION analytics.classify_review(actor uuid,ver uuid,org uuid,request uuid,k uuid,
    selected uuid,prior_revision integer,decision text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE prior analytics.review_decisions%ROWTYPE; current_revision integer;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    PERFORM analytics.authorize(actor,ver,org,request,'insights.record');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org AND principal_id=actor
        AND branch_scope='all' AND status='active') THEN
        RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501';
    END IF;
    PERFORM 1 FROM analytics.review_topics WHERE organization_id=org AND event_id=selected FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Unavailable review' USING ERRCODE='22023'; END IF;
    SELECT * INTO prior FROM analytics.review_decisions WHERE organization_id=org AND command_id=k;
    IF FOUND THEN
        IF prior.actor_id IS DISTINCT FROM actor OR prior.event_id IS DISTINCT FROM selected OR
           prior.classification IS DISTINCT FROM decision OR prior.revision IS DISTINCT FROM prior_revision+1 THEN
            RAISE EXCEPTION 'Changed retry' USING ERRCODE='23505';
        END IF;
        RETURN jsonb_build_object('revision',prior.revision,'replayed',true);
    END IF;
    SELECT coalesce(max(revision),0) INTO current_revision FROM analytics.review_decisions
        WHERE organization_id=org AND event_id=selected;
    IF current_revision IS DISTINCT FROM prior_revision THEN
        RAISE EXCEPTION 'Review changed' USING ERRCODE='23505';
    END IF;
    INSERT INTO analytics.review_decisions(organization_id,event_id,revision,classification,actor_id,request_id,command_id)
    VALUES(org,selected,current_revision+1,decision,actor,request,k);
    RETURN jsonb_build_object('revision',current_revision+1,'replayed',false);
END $$;

CREATE FUNCTION analytics.review_queue(actor uuid,ver uuid,org uuid,request uuid,
    lang text,subject text,start_at integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE zone text; today date; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org AND principal_id=actor
        AND branch_scope='all' AND status='active') THEN
        RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501';
    END IF;
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 THEN
        RAISE EXCEPTION 'Invalid page' USING ERRCODE='22023';
    END IF;
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    today := (statement_timestamp() AT TIME ZONE zone)::date;
    WITH reviews AS MATERIALIZED (
        SELECT e.id,(e.occurred_at AT TIME ZONE zone)::date AS day,e.sentiment AS automatic,
            t.topic,t.language,t.signals,d.classification,coalesce(d.revision,0) AS revision
        FROM analytics.channel_events e JOIN analytics.review_topics t ON t.organization_id=org AND t.event_id=e.id
        LEFT JOIN LATERAL (SELECT classification,revision FROM analytics.review_decisions
            WHERE organization_id=org AND event_id=e.id ORDER BY revision DESC LIMIT 1) d ON true
        WHERE e.organization_id=org AND e.kind='review' AND e.consent
          AND e.occurred_at>=((today-59)::timestamp AT TIME ZONE zone) AND e.occurred_at<=statement_timestamp()
          AND (lang='all' OR t.language=lang) AND (subject='all' OR t.topic=subject)
    ), queue AS (
        SELECT * FROM reviews WHERE automatic IN ('negative','uncertain') OR classification IS NOT NULL
        ORDER BY (revision=0) DESC,day DESC,id LIMIT 21 OFFSET start_at
    )
    SELECT jsonb_build_object('date',today,'total',count(*),
        'abstentions',count(*) FILTER(WHERE automatic='uncertain'),
        'pending',count(*) FILTER(WHERE revision=0 AND automatic IN ('negative','uncertain')),
        'recent_negative',count(*) FILTER(WHERE coalesce(classification,automatic)='negative' AND day>=today-29),
        'prior_negative',count(*) FILTER(WHERE coalesce(classification,automatic)='negative' AND day<today-29),
        'items',coalesce((SELECT jsonb_agg(q ORDER BY (revision=0) DESC,day DESC,id) FROM queue q),'[]'))
    INTO result FROM reviews;
    RETURN result;
END $$;

REVOKE ALL ON FUNCTION analytics.record_signals(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.review_queue(uuid,uuid,uuid,uuid,text,text,integer),
    analytics.classify_review(uuid,uuid,uuid,uuid,uuid,uuid,integer,text)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.record_signals(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.review_queue(uuid,uuid,uuid,uuid,text,text,integer),
    analytics.classify_review(uuid,uuid,uuid,uuid,uuid,uuid,integer,text) TO perodeai_app;
"""

REVERSE = r"""
-- Only reverse on an empty rehearsal database. Preserve live decisions and signals.
DO $guard$
BEGIN
    IF EXISTS (SELECT FROM analytics.review_decisions) OR
       EXISTS (SELECT FROM analytics.review_topics WHERE signals IS NOT NULL OR language<>'unknown') THEN
        RAISE EXCEPTION 'Keep feedback evidence. Revert the application only.';
    END IF;
END $guard$;
DROP FUNCTION analytics.record_signals(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.review_queue(uuid,uuid,uuid,uuid,text,text,integer),
    analytics.classify_review(uuid,uuid,uuid,uuid,uuid,uuid,integer,text);
DROP TABLE analytics.review_decisions;
ALTER TABLE analytics.review_topics DROP COLUMN signals,DROP COLUMN language;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0009_channels")]
    operations = [migrations.RunSQL(SQL, reverse_sql=REVERSE)]
