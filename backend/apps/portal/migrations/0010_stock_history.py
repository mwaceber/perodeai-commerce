from django.db import migrations

SQL = r"""
-- Page by operation, never by leg. Looking up a destination or one movement
-- must return both sides of a transfer in the same response.
CREATE FUNCTION platform.stock_history(
    actor uuid,ver uuid,org uuid,request uuid,term text,start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; zone text;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    PERFORM commerce_inventory.require_permission(actor,ver,org,'inventory.audit.read',request);
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000
        OR term IS NULL OR length(term)>128 THEN
        RAISE EXCEPTION 'Invalid history filters' USING ERRCODE='22023';
    END IF;
    WITH page AS (
        SELECT op.id,op.operation_type,op.occurred_at,op.actor_principal_id,op.reason
        FROM commerce_inventory.inventory_operations op WHERE op.organization_id=org
        AND EXISTS (
            SELECT FROM commerce_inventory.stock_movements m
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=m.warehouse_id
            JOIN commerce_inventory.inventory_lots l ON l.organization_id=org AND l.id=m.lot_id
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=l.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
            WHERE m.organization_id=org AND m.operation_id=op.id
              AND (term='' OR strpos(lower(concat_ws(' ',op.id,m.id,v.sku,l.lot_code,
                op.operation_type,op.reason,w.name,w.code)),lower(term))>0)
        ) ORDER BY op.occurred_at DESC,op.id LIMIT 51 OFFSET start_at
    )
    SELECT jsonb_agg(jsonb_build_object(
        'id',p.id,'actor',p.actor_principal_id,'reason',p.reason,'type',p.operation_type,
        'time',to_char(p.occurred_at AT TIME ZONE zone,'YYYY-MM-DD HH24:MI:SS'),'timezone',zone,
        'legs',(SELECT jsonb_agg(jsonb_build_object(
            'id',m.id,'type',m.movement_type,'warehouse',w.name,'code',w.code,'sku',v.sku,
            'lot',l.lot_code,'unit',v.unit_code,'quantity',m.quantity_delta::text,
            'reserved',m.reserved_delta::text,'version',m.balance_version::text
        ) ORDER BY m.quantity_delta,m.id)
        FROM commerce_inventory.stock_movements m
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=m.warehouse_id
        JOIN commerce_inventory.inventory_lots l ON l.organization_id=org AND l.id=m.lot_id
        JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=l.item_id
        JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
        WHERE m.organization_id=org AND m.operation_id=p.id)
    ) ORDER BY p.occurred_at DESC,p.id) INTO result FROM page p;
    RETURN coalesce(result,'[]'::jsonb);
END $$;
REVOKE ALL ON FUNCTION platform.stock_history(uuid,uuid,uuid,uuid,text,integer)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.stock_history(uuid,uuid,uuid,uuid,text,integer) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0009_tracking")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION platform.stock_history(uuid,uuid,uuid,uuid,text,integer)",
        )
    ]
