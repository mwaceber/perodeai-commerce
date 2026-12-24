from django.db import migrations

SQL = r"""
CREATE FUNCTION platform.counter_options(
    actor uuid, session_version uuid, org uuid, request uuid, location uuid, term text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE res jsonb; currency text;
BEGIN
    PERFORM commerce_sales.require_permission(actor,session_version,org,'sales.write',request);
    SELECT base_currency INTO currency FROM tenancy.organizations WHERE id=org;
    IF location IS NOT NULL THEN
        PERFORM commerce_inventory.require_warehouse(org,actor,location);
    END IF;
    SELECT jsonb_build_object(
        'currency',currency,'scale',commerce_sales.currency_scale(currency),
        'warehouses',coalesce((SELECT jsonb_agg(jsonb_build_object('id',w.id,
            'name',b.name || ' · ' || w.name || ' (' || w.code || ')') ORDER BY w.name,w.id)
            FROM commerce_inventory.warehouses w JOIN tenancy.branches b
              ON b.organization_id=w.organization_id AND b.id=w.branch_id
            WHERE w.organization_id=org AND w.is_active AND b.status='active'
              AND commerce_inventory.has_branch_access(org,actor,w.branch_id)),'[]'),
        'items',coalesce((SELECT jsonb_agg(items) FROM (
            SELECT l.id AS lot_id,l.lot_code,v.sku,v.unit_code,p.name,v.name AS variant,
                   price.selling_price::text AS unit_price,
                   coalesce(s.on_hand-s.reserved,0)::text AS available
            FROM commerce_inventory.inventory_lots l
            JOIN commerce_inventory.inventory_items i ON i.organization_id=l.organization_id AND i.id=l.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=i.organization_id AND v.id=i.variant_id
            JOIN commerce_catalog.products p ON p.organization_id=v.organization_id AND p.id=v.product_id
            JOIN LATERAL (SELECT selling_price,currency_code FROM commerce_catalog.variant_prices
                WHERE organization_id=org AND variant_id=v.id ORDER BY revision DESC LIMIT 1) price
              ON price.currency_code=currency
            JOIN commerce_inventory.stock_balances s ON s.organization_id=org AND s.lot_id=l.id
                AND s.warehouse_id=location AND s.on_hand>s.reserved AND price.selling_price>0
            WHERE location IS NOT NULL AND l.organization_id=org
                AND (term='' OR strpos(lower(p.name || ' ' || v.sku || ' ' || v.name || ' ' || l.lot_code),lower(term))>0)
                AND commerce_inventory.lot_is_eligible(org,l.id)
            ORDER BY (v.sku=upper(term)) DESC,p.name,v.sku,l.id LIMIT 101
        ) items),'[]')
    ) INTO res;
    RETURN res;
END $$;

-- An exact reference or full name is required. Do not return the whole directory.
CREATE FUNCTION platform.counter_customers(
    actor uuid, ver uuid, org uuid, request uuid, term text, start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM commerce_sales.require_permission(actor,ver,org,'sales.customer',request);
    IF NOT EXISTS (SELECT FROM commerce_inventory.warehouses w JOIN tenancy.branches b
        ON b.organization_id=w.organization_id AND b.id=w.branch_id
        WHERE w.organization_id=org AND w.is_active AND b.status='active'
        AND commerce_inventory.has_branch_access(org,actor,w.branch_id)) THEN
        RAISE EXCEPTION 'No active location' USING ERRCODE='42501';
    END IF;
    RETURN coalesce((SELECT jsonb_agg(matches) FROM (
        SELECT id,display_name,external_reference FROM commerce_crm.customers
        WHERE organization_id=org AND length(trim(term)) BETWEEN 1 AND 128
            AND lower(term) IN (lower(display_name),lower(external_reference))
        ORDER BY display_name,id LIMIT 26 OFFSET start_at
    ) matches),'[]'::jsonb);
END $$;

-- Show the operator's own completed sales only. No customer details, cost or tender references.
CREATE FUNCTION platform.counter_receipts(
    actor uuid, ver uuid, org uuid, request uuid, selected uuid, start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM commerce_sales.require_permission(actor,ver,org,'sales.read',request);
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 THEN
        RAISE EXCEPTION 'Invalid offset' USING ERRCODE='22023';
    END IF;
    WITH page AS (
        SELECT s.id,s.receipt_number,s.completed_at,s.net_amount,s.return_credit,
            s.net_received,s.outstanding_amount,s.refund_due,b.name AS branch,w.name AS warehouse,
            o.timezone
        FROM commerce_sales.sale_position s
        JOIN tenancy.organizations o ON o.id=s.organization_id
        JOIN tenancy.branches b ON b.organization_id=org AND b.id=s.branch_id
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=s.warehouse_id
        WHERE s.organization_id=org AND s.created_by=actor AND s.status='completed'
          AND (selected IS NULL OR s.id=selected)
          AND commerce_inventory.has_branch_access(org,actor,s.branch_id)
        ORDER BY s.completed_at DESC,s.id DESC LIMIT 11 OFFSET start_at
    )
    SELECT jsonb_agg(jsonb_build_object(
        'sale_id',p.id,'number','S-'||lpad(p.receipt_number::text,12,'0'),
        'branch',p.branch,'warehouse',p.warehouse,'timezone',p.timezone,
        'time',to_char(p.completed_at AT TIME ZONE p.timezone,'YYYY-MM-DD HH24:MI'),
        'total',p.net_amount::text,'credit',p.return_credit::text,'received',p.net_received::text,
        'due',p.outstanding_amount::text,'refundable',p.refund_due::text,
        'lines',(SELECT jsonb_agg(jsonb_build_object(
            'product',l.product_name,'variant',l.variant_name,'sku',l.sku,'unit',l.unit_code,
            'quantity',l.quantity::text,'price',l.unit_price::text,'total',l.net_amount::text,
            'movement',m.id,'delta',m.quantity_delta::text
        ) ORDER BY l.line_number)
        FROM commerce_sales.sale_lines l JOIN commerce_inventory.stock_movements m
          ON m.organization_id=org AND m.operation_id=l.inventory_operation_id
        WHERE l.organization_id=org AND l.sale_id=p.id)
    ) ORDER BY p.completed_at DESC,p.id DESC) INTO result FROM page p;
    IF selected IS NOT NULL AND result IS NULL THEN
        RAISE EXCEPTION 'Receipt unavailable' USING ERRCODE='42501';
    END IF;
    RETURN coalesce(result,'[]'::jsonb);
END $$;
REVOKE ALL ON FUNCTION platform.counter_options(uuid,uuid,uuid,uuid,uuid,text),
    platform.counter_customers(uuid,uuid,uuid,uuid,text,integer),
    platform.counter_receipts(uuid,uuid,uuid,uuid,uuid,integer)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.counter_options(uuid,uuid,uuid,uuid,uuid,text),
    platform.counter_customers(uuid,uuid,uuid,uuid,text,integer),
    platform.counter_receipts(uuid,uuid,uuid,uuid,uuid,integer) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0007_partial_checkout")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION platform.counter_options(uuid,uuid,uuid,uuid,uuid,text),
                    platform.counter_customers(uuid,uuid,uuid,uuid,text,integer),
                    platform.counter_receipts(uuid,uuid,uuid,uuid,uuid,integer)
            """,
        )
    ]
