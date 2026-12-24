from django.db import migrations

SQL = r"""
-- The public reporting role cannot choose an arbitrary cutoff or cohort.
CREATE FUNCTION analytics.buyer_snapshot(org uuid, cohort uuid[], boundary timestamptz, zone text)
RETURNS TABLE (id uuid,recency_days integer,frequency bigint,monetary text)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS $$
    SELECT c.id,(boundary AT TIME ZONE zone)::date-max((s.completed_at AT TIME ZONE zone)::date),
           count(s.id),coalesce(sum(s.net_amount-coalesce(r.credit,0)),0)::text
    FROM commerce_crm.customers c
    LEFT JOIN commerce_sales.sales s ON s.organization_id=org AND s.customer_id=c.id
        AND s.status='completed' AND s.completed_at<boundary
    LEFT JOIN LATERAL (
        SELECT sum(t.credit_amount) AS credit FROM commerce_sales.sale_returns t
        WHERE t.organization_id=org AND t.sale_id=s.id AND t.occurred_at<boundary
    ) r ON true
    WHERE c.organization_id=org AND c.id=ANY(cohort) AND c.created_at<boundary
    GROUP BY c.id
$$;
REVOKE ALL ON FUNCTION analytics.buyer_snapshot(uuid,uuid[],timestamptz,text)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION analytics.buyer_features(actor uuid,ver uuid,org uuid,request uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE base jsonb; zone text; cutoff date; cohort uuid[]; prior jsonb;
BEGIN
    -- channel_features delegates to planning_features for all-branch authorization.
    base:=analytics.channel_features(actor,ver,org,request);
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    cutoff:=(base->>'date')::date-60;
    SELECT array_agg((item->>'id')::uuid) INTO cohort
        FROM jsonb_array_elements(base->'customers') WITH ORDINALITY x(item,n) WHERE n<=500;
    SELECT coalesce(jsonb_agg(s ORDER BY s.id),'[]') INTO prior
        FROM analytics.buyer_snapshot(org,cohort,cutoff::timestamp AT TIME ZONE zone,zone) s;
    RETURN base||jsonb_build_object('buyer_cutoff',cutoff,'prior_customers',prior);
END $$;

CREATE FUNCTION analytics.buyer_history(actor uuid,ver uuid,org uuid,request uuid,selected uuid,start_at integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE zone text; currency_code text; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND status='active' AND branch_scope='all') THEN
        RAISE EXCEPTION 'Invalid reporting scope' USING ERRCODE='42501';
    END IF;
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 OR
       NOT EXISTS (SELECT FROM commerce_crm.customers WHERE organization_id=org AND id=selected) THEN
        RAISE EXCEPTION 'Invalid buyer history request' USING ERRCODE='22023';
    END IF;
    SELECT timezone,base_currency INTO zone,currency_code
        FROM tenancy.organizations WHERE id=org;
    WITH visits AS MATERIALIZED (
        SELECT (s.completed_at AT TIME ZONE zone)::date AS day,count(*) AS receipts,
            sum(s.net_amount) AS original,sum(s.return_credit) AS credits,sum(s.net_revenue) AS net
        FROM commerce_sales.sale_position s
        WHERE s.organization_id=org AND s.customer_id=selected AND s.status='completed'
        GROUP BY 1
    ), page AS (
        SELECT day,receipts,original::text,credits::text,net::text
        FROM visits ORDER BY day DESC LIMIT 20 OFFSET start_at
    )
    SELECT jsonb_build_object('currency',currency_code,'timezone',zone,
        'date',(now() AT TIME ZONE zone)::date,'days',count(*),
        'frequency',coalesce(sum(receipts),0),'monetary',coalesce(sum(net),0)::text,
        'items',coalesce((SELECT jsonb_agg(p ORDER BY p.day DESC) FROM page p),'[]'))
    INTO result FROM visits;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION analytics.buyer_features(uuid,uuid,uuid,uuid),
    analytics.buyer_history(uuid,uuid,uuid,uuid,uuid,integer)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.buyer_features(uuid,uuid,uuid,uuid),
    analytics.buyer_history(uuid,uuid,uuid,uuid,uuid,integer) TO perodeai_app;
"""

REVERSE = """
DROP FUNCTION analytics.buyer_history(uuid,uuid,uuid,uuid,uuid,integer),
    analytics.buyer_features(uuid,uuid,uuid,uuid);
DROP FUNCTION analytics.buyer_snapshot(uuid,uuid[],timestamptz,text);
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0011_channel_records")]
    operations = [migrations.RunSQL(SQL, reverse_sql=REVERSE)]
