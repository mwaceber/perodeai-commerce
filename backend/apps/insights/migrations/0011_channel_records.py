from django.db import migrations

SQL = r"""
-- Reconcile the same all-time buckets as channel_features. Never join visits
-- or expose customer details, payment credentials or command keys.
CREATE FUNCTION analytics.channel_records(actor uuid,ver uuid,org uuid,request uuid,
    source_name text,campaign_code text,record_type text,start_at integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE zone text; currency_code text; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND status='active' AND branch_scope='all') THEN
        RAISE EXCEPTION 'Invalid reporting scope' USING ERRCODE='42501';
    END IF;
    IF source_name IS NULL OR source_name NOT IN
        ('web','store','whatsapp','social','marketplace','unattributed')
        OR campaign_code IS NULL OR campaign_code !~ '^[A-Z0-9_-]{0,32}$'
        OR record_type IS NULL OR record_type NOT IN ('receipts','spend')
        OR (source_name='unattributed' AND (campaign_code<>'' OR record_type='spend'))
        OR start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 THEN
        RAISE EXCEPTION 'Invalid channel selection' USING ERRCODE='22023';
    END IF;
    SELECT timezone,base_currency INTO zone,currency_code
    FROM tenancy.organizations WHERE id=org;
    IF record_type='spend' THEN
        WITH entries AS MATERIALIZED (
            SELECT e.id,e.occurred_at,e.amount FROM analytics.channel_events e
            WHERE e.organization_id=org AND e.channel=source_name
              AND e.campaign=campaign_code AND e.kind='spend'
        ), page AS (
            SELECT occurred_at,id,amount FROM entries
            ORDER BY occurred_at DESC,id DESC LIMIT 20 OFFSET start_at
        )
        SELECT jsonb_build_object('count',count(*),'spend',sum(amount)::text,
            'items',coalesce((SELECT jsonb_agg(jsonb_build_object(
                'recorded',occurred_at AT TIME ZONE zone,'amount',amount::text)
                ORDER BY occurred_at DESC,id DESC) FROM page),'[]'))
        INTO result FROM entries;
    ELSE
        WITH entries AS MATERIALIZED (
            SELECT s.receipt_number,s.completed_at,s.net_amount,s.return_credit,
                s.total_refunded,s.net_cogs,s.net_revenue
            FROM commerce_sales.sale_position s
            LEFT JOIN analytics.channel_events e ON e.organization_id=org AND e.sale_id=s.id
            WHERE s.organization_id=org AND s.status='completed'
              AND coalesce(e.channel,'unattributed')=source_name
              AND coalesce(e.campaign,'')=campaign_code
        ), page AS (
            SELECT * FROM entries ORDER BY completed_at DESC,receipt_number DESC
            LIMIT 20 OFFSET start_at
        )
        SELECT jsonb_build_object('count',count(*),
            'original_sales',coalesce(sum(net_amount),0)::text,
            'credits',coalesce(sum(return_credit),0)::text,
            'refunds',coalesce(sum(total_refunded),0)::text,
            'revenue',coalesce(sum(net_revenue),0)::text,
            'cost',coalesce(sum(net_cogs),0)::text,
            'items',coalesce((SELECT jsonb_agg(jsonb_build_object(
                'number','S-'||lpad(receipt_number::text,12,'0'),
                'recorded',completed_at AT TIME ZONE zone,
                'original_sales',net_amount::text,'credits',return_credit::text,
                'refunds',total_refunded::text,'revenue',net_revenue::text,'cost',net_cogs::text)
                ORDER BY completed_at DESC,receipt_number DESC) FROM page),'[]'))
        INTO result FROM entries;
    END IF;
    RETURN result || jsonb_build_object('currency',currency_code,'timezone',zone);
END $$;
REVOKE ALL ON FUNCTION analytics.channel_records(uuid,uuid,uuid,uuid,text,text,text,integer)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.channel_records(uuid,uuid,uuid,uuid,text,text,text,integer)
    TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0010_review_decisions")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.channel_records(uuid,uuid,uuid,uuid,text,text,text,integer)",
        )
    ]
