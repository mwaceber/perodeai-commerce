from django.db import migrations

CURRENT_PRODUCTS = r"""
CREATE OR REPLACE VIEW analytics.current_products WITH (security_invoker=true) AS
SELECT v.organization_id,v.id AS variant_id,p.name AS product,v.name AS variant,
       v.sku,v.unit_code,price.selling_price AS price,o.base_currency AS currency,
       coalesce(stock.available,0) AS available,stock.unit_cost
FROM commerce_catalog.product_variants v
JOIN commerce_catalog.products p ON p.organization_id=v.organization_id AND p.id=v.product_id
JOIN tenancy.organizations o ON o.id=v.organization_id
LEFT JOIN LATERAL (
    SELECT currency_code,selling_price FROM commerce_catalog.variant_prices
    WHERE organization_id=v.organization_id AND variant_id=v.id
    ORDER BY revision DESC LIMIT 1
) price ON price.currency_code=o.base_currency
LEFT JOIN LATERAL (
    SELECT sum(b.on_hand-b.reserved) AS available,
           round(sum(b.inventory_value)/nullif(sum(b.on_hand),0),6) AS unit_cost
    FROM commerce_inventory.inventory_items i
    JOIN commerce_inventory.inventory_lots l ON l.organization_id=i.organization_id AND l.item_id=i.id
    JOIN commerce_inventory.stock_balances b ON b.organization_id=l.organization_id AND b.lot_id=l.id
    JOIN commerce_inventory.warehouses w ON w.organization_id=b.organization_id AND w.id=b.warehouse_id
    JOIN tenancy.branches br ON br.organization_id=w.organization_id AND br.id=w.branch_id
    WHERE i.organization_id=v.organization_id AND i.variant_id=v.id AND w.is_active
      AND br.status='active' AND (l.expires_on IS NULL OR l.expires_on > (now() AT TIME ZONE o.timezone)::date)
) stock ON true
WHERE v.status='active' AND p.status='active';
"""
# The inventory engine and published offers accept expiry day itself.
INCLUSIVE = CURRENT_PRODUCTS.replace("l.expires_on >", "l.expires_on >=")

SQL = r"""
CREATE FUNCTION analytics.planning_features(actor uuid,ver uuid,org uuid,request uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE base jsonb; today date; zone text; enriched jsonb;
BEGIN
    base := analytics.qualified_features(actor,ver,org,request);
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org
        AND principal_id=actor AND branch_scope='all' AND status='active') THEN
        RAISE EXCEPTION 'Planning report denied' USING ERRCODE='42501';
    END IF;
    today := (base->>'date')::date;
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    WITH products AS MATERIALIZED (
        SELECT x.item,x.n,(x.item->>'variant_id')::uuid AS variant_id
        FROM jsonb_array_elements(base->'stock') WITH ORDINALITY x(item,n)
    ), first_stock AS (
        SELECT i.variant_id,(min(m.occurred_at) AT TIME ZONE zone)::date AS first_day
        FROM commerce_inventory.inventory_items i
        JOIN products p ON p.variant_id=i.variant_id
        JOIN commerce_inventory.inventory_lots l ON l.organization_id=org AND l.item_id=i.id
        JOIN commerce_inventory.stock_movements m ON m.organization_id=org AND m.lot_id=l.id
        WHERE i.organization_id=org AND m.quantity_delta>0 GROUP BY i.variant_id
    ), incoming AS (
        SELECT l.variant_id,count(DISTINCT o.id) AS orders,
               min(o.expected_delivery_date) AS next_delivery,
               sum(l.unreceived_quantity) AS pending,
               sum(l.unreceived_quantity) FILTER(WHERE o.expected_delivery_date<today) AS late
        FROM commerce_procurement.purchase_orders o
        JOIN commerce_procurement.order_line_position l ON l.organization_id=org AND l.purchase_order_id=o.id
        JOIN products p ON p.variant_id=l.variant_id
        WHERE o.organization_id=org AND o.status IN ('ordered','partially_received')
          AND l.unreceived_quantity>0
        GROUP BY l.variant_id
    )
    SELECT coalesce(jsonb_agg(p.item||jsonb_build_object(
        'sku',v.sku,'observed_days',greatest(0,least(30,coalesce(today-f.first_day-1,0))),
        'pending_orders',coalesce(i.orders,0),'next_delivery',i.next_delivery,
        'pending_units',coalesce(i.pending,0)::text,'late_units',coalesce(i.late,0)::text
    ) ORDER BY p.n),'[]') INTO enriched
    FROM products p LEFT JOIN first_stock f USING(variant_id) LEFT JOIN incoming i USING(variant_id)
    JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=p.variant_id;
    RETURN jsonb_set(base,'{stock}',enriched);
END $$;
REVOKE ALL ON FUNCTION analytics.planning_features(uuid,uuid,uuid,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.planning_features(uuid,uuid,uuid,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0005_sku_history")]
    operations = [
        migrations.RunSQL(INCLUSIVE, reverse_sql=CURRENT_PRODUCTS),
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.planning_features(uuid,uuid,uuid,uuid)",
        ),
    ]
