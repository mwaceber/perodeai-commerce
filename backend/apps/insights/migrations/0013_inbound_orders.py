from django.db import migrations

SQL = r"""
CREATE FUNCTION analytics.inbound_orders(actor uuid,ver uuid,org uuid,request uuid,
    selected uuid,start_at integer)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE today date; code text; unit text; result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND status='active' AND branch_scope='all') THEN
        RAISE EXCEPTION 'Invalid reporting scope' USING ERRCODE='42501';
    END IF;
    SELECT (now() AT TIME ZONE t.timezone)::date,v.sku,v.unit_code INTO today,code,unit
    FROM commerce_catalog.product_variants v
    JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
    JOIN tenancy.organizations t ON t.id=org
    WHERE v.organization_id=org AND v.id=selected AND v.status='active' AND p.status='active';
    IF NOT FOUND OR start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 THEN
        RAISE EXCEPTION 'Invalid stock selection' USING ERRCODE='22023';
    END IF;
    -- Match planning_features. A purchase return does not reopen an order.
    WITH inbound AS MATERIALIZED (
        SELECT o.id AS order_id,o.expected_delivery_date AS expected,
               s.name AS supplier,b.name AS branch,w.name AS warehouse,
               sum(l.quantity) AS ordered,sum(l.received_quantity) AS received,
               sum(l.unreceived_quantity) AS remaining
        FROM commerce_procurement.purchase_orders o
        JOIN commerce_procurement.order_line_position l
            ON l.organization_id=org AND l.purchase_order_id=o.id
        JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=o.supplier_id
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=o.warehouse_id
        JOIN tenancy.branches b ON b.organization_id=org AND b.id=o.branch_id
        WHERE o.organization_id=org AND o.status IN ('ordered','partially_received')
            AND l.variant_id=selected AND l.unreceived_quantity>0
        GROUP BY o.id,s.name,b.name,w.name
    ), page AS (
        SELECT order_id,expected,supplier,branch,warehouse,ordered::text,received::text,remaining::text
        FROM inbound ORDER BY expected,order_id LIMIT 20 OFFSET start_at
    )
    SELECT jsonb_build_object('date',today,'sku',code,'unit_code',unit,
        'pending_orders',count(*),'next_delivery',min(expected),
        'pending_units',coalesce(sum(remaining),0)::text,
        'late_units',coalesce(sum(remaining) FILTER (WHERE expected<today),0)::text,
        'items',coalesce((SELECT jsonb_agg(p ORDER BY p.expected,p.order_id) FROM page p),'[]'))
    INTO result FROM inbound;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION analytics.inbound_orders(uuid,uuid,uuid,uuid,uuid,integer)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.inbound_orders(uuid,uuid,uuid,uuid,uuid,integer) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0012_buyer_movement")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.inbound_orders(uuid,uuid,uuid,uuid,uuid,integer)",
        )
    ]
