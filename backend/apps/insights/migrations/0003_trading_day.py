from django.db import migrations

SQL = r"""
-- Date selects the original sale cohort. Its credits and payments are current.
-- One statement gives the totals and their supporting records the same snapshot.
CREATE FUNCTION analytics.trading_day(
    actor uuid, ver uuid, org uuid, request uuid, trading_date date, branch uuid, start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE zone text; currency text; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND branch_scope='all' AND status='active')
        OR (branch IS NOT NULL AND NOT EXISTS (
            SELECT FROM tenancy.branches WHERE organization_id=org AND id=branch
        )) THEN
        RAISE EXCEPTION 'Day report denied' USING ERRCODE='42501';
    END IF;
    SELECT timezone,base_currency INTO zone,currency FROM tenancy.organizations WHERE id=org;
    IF trading_date IS NULL OR trading_date > (now() AT TIME ZONE zone)::date
        OR start_at IS NULL OR start_at < 0 OR start_at > 1000000 THEN
        RAISE EXCEPTION 'Invalid date or offset' USING ERRCODE='22023';
    END IF;
    WITH positions AS MATERIALIZED (
        SELECT s.id,s.branch_id,s.receipt_number,s.completed_at,s.net_revenue,s.net_cogs,
            s.return_credit,s.net_received,s.outstanding_amount,s.refund_due
        FROM commerce_sales.sale_position s
        WHERE s.organization_id=org AND s.status='completed'
            AND (branch IS NULL OR s.branch_id=branch)
            AND s.completed_at >= (trading_date::timestamp AT TIME ZONE zone)
            AND s.completed_at < ((trading_date+1)::timestamp AT TIME ZONE zone)
    ), page AS (
        SELECT * FROM positions ORDER BY completed_at DESC,id DESC LIMIT 20 OFFSET start_at
    ), receipts AS (
        SELECT p.*,b.name AS branch_name,(
            SELECT coalesce(jsonb_agg(jsonb_build_object(
                'id',m.id,'sku',link.sku,'unit',link.unit_code,
                'quantity',m.quantity_delta::text,'value',m.value_delta::text
            ) ORDER BY m.occurred_at,m.id),'[]'::jsonb)
            FROM (
                SELECT l.sku,l.unit_code,l.inventory_operation_id
                FROM commerce_sales.sale_lines l WHERE l.organization_id=org AND l.sale_id=p.id
                UNION ALL
                SELECT l.sku,l.unit_code,r.inventory_operation_id
                FROM commerce_sales.sale_returns r JOIN commerce_sales.sale_lines l
                    ON l.organization_id=r.organization_id AND l.id=r.sale_line_id
                WHERE r.organization_id=org AND r.sale_id=p.id AND r.restock
            ) link
            JOIN commerce_inventory.stock_movements m
                ON m.organization_id=org AND m.operation_id=link.inventory_operation_id
        ) AS movements
        FROM page p JOIN tenancy.branches b ON b.organization_id=org AND b.id=p.branch_id
    )
    SELECT jsonb_build_object(
        'date',trading_date,'timezone',zone,'currency',currency,'as_of',statement_timestamp(),
        'orders',count(*),'revenue',coalesce(sum(net_revenue),0)::text,
        'cost',coalesce(sum(net_cogs),0)::text,
        'gross_profit',coalesce(sum(net_revenue-net_cogs),0)::text,
        'credits',coalesce(sum(return_credit),0)::text,
        'recorded',coalesce(sum(net_received),0)::text,
        'due',coalesce(sum(outstanding_amount),0)::text,
        'refundable',coalesce(sum(refund_due),0)::text,
        'receipts',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'number','S-'||lpad(r.receipt_number::text,12,'0'),'branch',r.branch_name,'revenue',r.net_revenue::text,
            'cost',r.net_cogs::text,'due',r.outstanding_amount::text,'movements',r.movements
        ) ORDER BY r.completed_at DESC,r.id DESC) FROM receipts r),'[]'::jsonb)
    ) INTO result FROM positions;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION analytics.trading_day(uuid,uuid,uuid,uuid,date,uuid,integer)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.trading_day(uuid,uuid,uuid,uuid,date,uuid,integer)
    TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0002_qualification")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.trading_day(uuid,uuid,uuid,uuid,date,uuid,integer)",
        )
    ]
