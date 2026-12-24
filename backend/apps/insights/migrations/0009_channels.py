from django.db import migrations

SQL = r"""
-- All-time, one organization and currency, matching the overview. Never join
-- anonymous campaign visitors to sale, payment or order identities.
CREATE FUNCTION analytics.channel_features(actor uuid,ver uuid,org uuid,request uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE base jsonb; enriched jsonb;
BEGIN
    base := analytics.planning_features(actor,ver,org,request);
    WITH original AS (
        SELECT item,item->>'channel' AS channel,item->>'campaign' AS campaign
        FROM jsonb_array_elements(base->'channels') item
    ), requests AS (
        SELECT 'web'::text AS channel,coalesce(b.campaign,'') AS campaign,
            count(*) AS requested,
            count(*) FILTER(WHERE b.state='cancelled') AS cancelled,
            count(*) FILTER(WHERE b.state='requested') AS pending,
            count(*) FILTER(WHERE b.sale_id IS NOT NULL) AS accepted,
            count(*) FILTER(WHERE b.currency<>base->>'currency') AS currency_conflicts
        FROM platform.online_orders b
        WHERE b.organization_id=org AND b.consent
        GROUP BY 2
    ), orders AS (
        SELECT coalesce(e.channel,'unattributed') AS channel,coalesce(e.campaign,'') AS campaign,
               sum(s.net_amount) AS original_sales,sum(s.return_credit) AS credits,
               sum(s.total_refunded) AS refunds,count(*) FILTER(WHERE s.return_credit>0) AS returned
        FROM commerce_sales.sale_position s
        LEFT JOIN analytics.channel_events e ON e.organization_id=org AND e.sale_id=s.id
        WHERE s.organization_id=org AND s.status='completed'
        GROUP BY 1,2
    ), spending AS (
        SELECT e.channel,e.campaign,count(*) AS spend_records,max(e.occurred_at) AS last_spend
        FROM analytics.channel_events e WHERE e.organization_id=org AND e.kind='spend'
        GROUP BY 1,2
    ), combined AS (
        SELECT channel,campaign,
          coalesce(o.item,jsonb_build_object('channel',channel,'campaign',campaign,'views',0,'carts',0,
            'orders',0,'revenue','0','cost','0','spend',NULL)) ||
          jsonb_build_object(
            'requested',r.requested,'cancelled',r.cancelled,'pending',r.pending,'accepted',r.accepted,
            'currency_conflicts',coalesce(r.currency_conflicts,0),
            'original_sales',coalesce(s.original_sales,0)::text,'credits',coalesce(s.credits,0)::text,
            'refunds',coalesce(s.refunds,0)::text,'returned',coalesce(s.returned,0),
            'spend_records',coalesce(p.spend_records,0),'last_spend',p.last_spend
          ) AS value
        FROM original o FULL JOIN requests r USING(channel,campaign)
        LEFT JOIN orders s USING(channel,campaign)
        LEFT JOIN spending p USING(channel,campaign)
        ORDER BY channel,campaign LIMIT 501
    )
    SELECT coalesce(jsonb_agg(value ORDER BY channel,campaign),'[]') INTO enriched FROM combined;
    RETURN jsonb_set(base,'{channels}',enriched);
END $$;
REVOKE ALL ON FUNCTION analytics.channel_features(uuid,uuid,uuid,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.channel_features(uuid,uuid,uuid,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0008_budget")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.channel_features(uuid,uuid,uuid,uuid)",
        )
    ]
