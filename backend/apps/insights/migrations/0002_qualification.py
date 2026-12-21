from django.db import migrations

SQL = r"""
CREATE TABLE analytics.review_topics (
    organization_id uuid NOT NULL,
    event_id uuid NOT NULL,
    topic text NOT NULL CHECK(topic IN ('delivery','price','service','quality','other')),
    PRIMARY KEY(organization_id,event_id),
    FOREIGN KEY(organization_id,event_id) REFERENCES analytics.channel_events(organization_id,id)
);
ALTER TABLE analytics.review_topics ENABLE ROW LEVEL SECURITY;
ALTER TABLE analytics.review_topics FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_only ON analytics.review_topics TO perodeai_owner USING(true) WITH CHECK(true);
REVOKE ALL ON analytics.review_topics FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION analytics.record_feedback(actor uuid,ver uuid,org uuid,request uuid,k uuid,data jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    -- Keep the original event digest stable across changes to the topic vocabulary.
    result:=analytics.record_event(actor,ver,org,request,k,data-'topic');
    IF data->>'kind'='review' AND (result->>'replayed')::boolean IS FALSE THEN
        INSERT INTO analytics.review_topics VALUES(org,k,data->>'topic');
    END IF;
    RETURN result;
END $$;

CREATE FUNCTION analytics.qualified_features(actor uuid,ver uuid,org uuid,request uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE base jsonb; zone text; today date; extra jsonb;
BEGIN
    base:=analytics.features(actor,ver,org,request);
    today:=(base->>'date')::date;
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    WITH visits AS (
        SELECT s.customer_id,(s.completed_at AT TIME ZONE zone)::date AS day
        FROM commerce_sales.sales s
        WHERE s.organization_id=org AND s.status='completed' AND s.customer_id IS NOT NULL
            AND s.completed_at >= ((today-425)::timestamp AT TIME ZONE zone)
    ), history AS (
        SELECT customer_id,count(DISTINCT day) FILTER(WHERE day>=today-365 AND day<today) AS n,
            min(day) FILTER(WHERE day>=today-365 AND day<today) AS first_day,
            max(day) FILTER(WHERE day<today) AS last_day,
            count(DISTINCT day) FILTER(WHERE day<today-60) AS past_n,
            min(day) FILTER(WHERE day<today-60) AS past_first,
            max(day) FILTER(WHERE day<today-60) AS past_last,
            count(*) FILTER(WHERE day>=today-60 AND day<today) AS subsequent
        FROM visits GROUP BY customer_id
    ), cadence AS (
        SELECT customer_id,n,today-last_day AS age,last_day-first_day AS span,
            past_n,today-60-past_last AS prior_age,past_last-past_first AS prior_span,subsequent
        FROM history
    ), daily AS (
        SELECT l.variant_id,(s.completed_at AT TIME ZONE zone)::date AS day,sum(l.quantity) AS qty
        FROM commerce_sales.sales s JOIN commerce_sales.sale_lines l
            ON l.organization_id=org AND l.sale_id=s.id
        WHERE s.organization_id=org AND s.status='completed'
            AND s.completed_at >= ((today-30)::timestamp AT TIME ZONE zone)
            AND s.completed_at < (today::timestamp AT TIME ZONE zone)
        GROUP BY 1,2
    ), leads AS (
        SELECT l.variant_id,r.purchase_order_id,
            greatest(1,ceil(extract(epoch FROM (min(r.received_at)-o.ordered_at))/86400)) AS days
        FROM commerce_procurement.goods_receipt_lines g
        JOIN commerce_procurement.goods_receipts r ON r.organization_id=org AND r.id=g.receipt_id
        JOIN commerce_procurement.purchase_order_lines l ON l.organization_id=org AND l.id=g.purchase_order_line_id
        JOIN commerce_procurement.purchase_orders o ON o.organization_id=org AND o.id=r.purchase_order_id
        WHERE g.organization_id=org AND o.ordered_at IS NOT NULL AND r.received_at>=o.ordered_at
            AND o.ordered_at>=((today-365)::timestamp AT TIME ZONE zone)
        GROUP BY l.variant_id,r.purchase_order_id,o.ordered_at
    ), lead_summary AS (
        SELECT variant_id,count(*) AS deliveries,ceil(avg(days))::int AS lead FROM leads GROUP BY variant_id
    ), velocity AS (
        SELECT variant_id,sum(qty*qty)::text AS squares,count(*) AS selling_days
        FROM daily GROUP BY variant_id
    ), topics AS (
        SELECT coalesce(t.topic,'other') AS topic,count(*) AS reviews,
            count(*) FILTER(WHERE e.sentiment='negative') AS complaints,
            count(*) FILTER(WHERE e.sentiment='negative' AND (e.occurred_at AT TIME ZONE zone)::date>=today-29) AS recent,
            count(*) FILTER(WHERE e.sentiment='negative' AND (e.occurred_at AT TIME ZONE zone)::date
                BETWEEN today-59 AND today-30) AS prior
        FROM analytics.channel_events e LEFT JOIN analytics.review_topics t
            ON t.organization_id=org AND t.event_id=e.id
        WHERE e.organization_id=org AND e.kind='review' GROUP BY 1
    ), journeys AS (
        SELECT campaign,visitor,min(created_at) FILTER(WHERE kind='view') AS viewed,
            min(created_at) FILTER(WHERE kind='cart') AS added
        FROM platform.shop_events WHERE organization_id=org GROUP BY campaign,visitor
    ), paths AS (
        SELECT campaign,count(*) FILTER(WHERE viewed IS NOT NULL) AS started,
            count(*) FILTER(WHERE added>=viewed) AS progressed,
            count(*) FILTER(WHERE added IS NOT NULL AND (viewed IS NULL OR added<viewed)) AS out_of_order
        FROM journeys GROUP BY campaign ORDER BY campaign LIMIT 501
    )
    SELECT jsonb_build_object(
        'customers',coalesce((SELECT jsonb_agg(x.item||coalesce(to_jsonb(c)-'customer_id','{}') ORDER BY x.n)
            FROM jsonb_array_elements(base->'customers') WITH ORDINALITY x(item,n)
            LEFT JOIN cadence c ON c.customer_id=(x.item->>'id')::uuid),'[]'),
        'stock',coalesce((SELECT jsonb_agg(x.item||jsonb_build_object('lead_days',l.lead,
            'deliveries',coalesce(l.deliveries,0),'squares',v.squares,'selling_days',coalesce(v.selling_days,0)) ORDER BY x.n)
            FROM jsonb_array_elements(base->'stock') WITH ORDINALITY x(item,n)
            LEFT JOIN velocity v ON v.variant_id=(x.item->>'variant_id')::uuid
            LEFT JOIN lead_summary l ON l.variant_id=(x.item->>'variant_id')::uuid),'[]'),
        'topics',coalesce((SELECT jsonb_agg(t ORDER BY topic) FROM topics t),'[]'),
        'journeys',coalesce((SELECT jsonb_agg(p ORDER BY campaign) FROM paths p),'[]'),
        'holdout',coalesce((SELECT jsonb_agg(jsonb_build_array(prior_age,prior_span,past_n,subsequent))
            FROM (SELECT * FROM cadence WHERE past_n>=3 ORDER BY customer_id LIMIT 5000) c),'[]')
    ) INTO extra;
    RETURN base||extra;
END $$;
REVOKE ALL ON FUNCTION analytics.record_feedback(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.qualified_features(uuid,uuid,uuid,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.record_feedback(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.qualified_features(uuid,uuid,uuid,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0001_features"), ("portal", "0006_reconciliation")]
    operations = [migrations.RunSQL(sql=SQL)]
