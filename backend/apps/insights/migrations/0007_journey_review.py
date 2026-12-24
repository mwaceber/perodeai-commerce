from django.db import migrations

SQL = r"""
-- A visit is a campaign-local, page-lifetime token, never a customer or order.
-- Group before filtering so a later cart cannot move a visit to a new cohort.
CREATE FUNCTION analytics.journey_review(actor uuid,ver uuid,org uuid,request uuid,days integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE zone text; today date; first_date date; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND branch_scope='all' AND status='active') THEN
        RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501';
    END IF;
    IF days IS NULL OR days NOT IN (7,30,90,365) THEN
        RAISE EXCEPTION 'Invalid period' USING ERRCODE='22023';
    END IF;
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    today := (statement_timestamp() AT TIME ZONE zone)::date;
    first_date := today-days+1;
    WITH sessions AS (
        SELECT campaign,visitor,min(created_at) AS started,
            min(created_at) FILTER(WHERE kind='view') AS viewed,
            min(created_at) FILTER(WHERE kind='cart') AS cart
        FROM platform.shop_events
        WHERE organization_id=org AND created_at<=statement_timestamp()
        GROUP BY campaign,visitor
    ), cohorts AS (
        SELECT campaign,count(*) AS visits,count(viewed) AS views,count(cart) AS carts,
               count(*) FILTER(WHERE cart>=viewed) AS progressed,
               count(*) FILTER(WHERE cart<viewed) AS reversed,
               count(*) FILTER(WHERE viewed IS NULL) AS missing_view,
               count(*) FILTER(WHERE cart IS NULL) AS view_only
        FROM sessions WHERE started >= (first_date::timestamp AT TIME ZONE zone)
        GROUP BY campaign ORDER BY count(*) DESC,campaign LIMIT 501
    )
    SELECT coalesce(jsonb_agg(c ORDER BY visits DESC,campaign),'[]') INTO result FROM cohorts c;
    RETURN jsonb_build_object('from_date',first_date,'through_date',today,'timezone',zone,
        'as_of',statement_timestamp(),'campaigns',result);
END $$;
REVOKE ALL ON FUNCTION analytics.journey_review(uuid,uuid,uuid,uuid,integer)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.journey_review(uuid,uuid,uuid,uuid,integer) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0006_planning")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.journey_review(uuid,uuid,uuid,uuid,integer)",
        )
    ]
