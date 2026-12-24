from django.db import migrations

SQL = r"""
-- The general retail lookup also exposes a customer directory. Give managers
-- a separate receiving projection scoped to active assigned warehouses.
CREATE FUNCTION platform.receiving_lookup(
    actor uuid,ver uuid,org uuid,request uuid,resource text,term text,start_at integer,selected uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; location uuid;
BEGIN
    IF commerce_procurement.require_permission(actor,ver,org,'procurement.receive',request)<>'manager' THEN
        RAISE EXCEPTION 'Manager required' USING ERRCODE='42501';
    END IF;
    PERFORM commerce_procurement.require_permission(actor,ver,org,'procurement.read',request);
    PERFORM commerce_procurement.require_permission(actor,ver,org,'procurement.cost',request);
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 OR term IS NULL OR length(term)>128 THEN
        RAISE EXCEPTION 'Invalid filter' USING ERRCODE='22023';
    END IF;
    IF resource='orders' AND selected IS NULL THEN
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT p.id,s.name AS supplier,s.code,w.name AS warehouse,w.code AS warehouse_code,
                b.name AS branch,p.expected_delivery_date,p.status
            FROM commerce_procurement.purchase_orders p
            JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=p.supplier_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=p.warehouse_id
            JOIN tenancy.branches b ON b.organization_id=org AND b.id=w.branch_id
            WHERE p.organization_id=org AND p.status IN ('ordered','partially_received')
              AND w.is_active AND b.status='active' AND commerce_inventory.has_branch_access(org,actor,b.id)
              AND strpos(lower(concat_ws(' ',p.id,s.name,s.code,w.name,w.code,b.name)),lower(term))>0
            ORDER BY p.expected_delivery_date,p.id LIMIT 26 OFFSET start_at
        ) x;
    ELSIF resource='lines' AND selected IS NOT NULL THEN
        SELECT warehouse_id INTO location FROM commerce_procurement.purchase_orders
            WHERE organization_id=org AND id=selected;
        PERFORM commerce_inventory.require_warehouse(org,actor,location);
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT l.id,l.sku_snapshot AS sku,l.description_snapshot AS description,v.unit_code,
                l.unreceived_quantity::text AS remaining,l.unit_cost::text AS unit_cost,
                coalesce((SELECT jsonb_agg(jsonb_build_object('id',b.id,'name',b.lot_code) ORDER BY b.lot_code,b.id)
                    FROM commerce_inventory.inventory_items i
                    JOIN commerce_inventory.inventory_lots b ON b.organization_id=org AND b.item_id=i.id
                    WHERE i.organization_id=org AND i.variant_id=l.variant_id
                      AND commerce_inventory.lot_is_eligible(org,b.id)),'[]') AS lots
            FROM commerce_procurement.order_line_position l
            JOIN commerce_procurement.purchase_orders p ON p.organization_id=org AND p.id=l.purchase_order_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=l.variant_id
            WHERE l.organization_id=org AND l.purchase_order_id=selected
              AND p.status IN ('ordered','partially_received') AND l.unreceived_quantity>0
            ORDER BY l.line_number
        ) x;
    ELSE
        RAISE EXCEPTION 'Invalid resource' USING ERRCODE='22023';
    END IF;
    RETURN coalesce(result,'[]');
END $$;

CREATE FUNCTION platform.receiving_command(
    actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE role_name text; prior platform.retail_commands%ROWTYPE; location uuid; purchase uuid; res jsonb;
    digest bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
BEGIN
    role_name := tenancy.require_customer_org_role(actor,ver,org,request);
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF op='counter_resolve' AND prior.result->>'action' IS DISTINCT FROM 'branch_receipt' THEN
        RETURN platform.product_request_command(actor,ver,org,request,k,op,data);
    END IF;
    IF role_name<>'manager' THEN RAISE EXCEPTION 'Manager required' USING ERRCODE='42501'; END IF;
    PERFORM commerce_procurement.require_permission(actor,ver,org,'procurement.receive',request);
    PERFORM commerce_procurement.require_permission(actor,ver,org,'procurement.cost',request);
    IF k IS NULL OR op IS NULL OR op NOT IN ('branch_receipt','counter_resolve')
        OR (op='branch_receipt' AND data->'confirmed' IS DISTINCT FROM 'true'::jsonb) THEN
        RAISE EXCEPTION 'Confirmation required' USING ERRCODE='22023';
    END IF;
    IF prior.command_key IS NOT NULL THEN
        IF op<>'counter_resolve' AND (prior.action<>'commercial' OR prior.fingerprint IS DISTINCT FROM digest) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        PERFORM commerce_inventory.require_warehouse(org,actor,(prior.result->>'warehouse_id')::uuid);
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    purchase := (data->>'purchase_order_id')::uuid;
    SELECT warehouse_id INTO location FROM commerce_procurement.purchase_orders
        WHERE organization_id=org AND id=purchase;
    PERFORM commerce_inventory.require_warehouse(org,actor,location);
    res := commerce_procurement.customer_command(actor,ver,org,gen_random_uuid(),
        'receipt.create',data-'confirmed',request);
    res := jsonb_build_object('receipt_id',res->>'receipt_id','purchase_order_id',purchase,
        'warehouse_id',location,'action',op,'committed',true,'replayed',false);
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,res);
    RETURN res;
END $$;

-- Include inactive and archived items so an unavailable SKU is explainable.
CREATE FUNCTION platform.sku_match(actor uuid,ver uuid,org uuid,request uuid,code text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    PERFORM commerce_catalog.require_permission(actor,ver,org,'catalog.read',request);
    RETURN coalesce((SELECT jsonb_agg(jsonb_build_object('id',v.id,'sku',v.sku,'name',p.name,
        'variant',v.name,'unit_code',v.unit_code,'status',v.status,'product_status',p.status))
        FROM commerce_catalog.product_variants v
        JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
        WHERE v.organization_id=org AND v.sku=upper(code)),'[]');
END $$;

REVOKE ALL ON FUNCTION platform.receiving_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid),
    platform.receiving_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
    platform.sku_match(uuid,uuid,uuid,uuid,text)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.receiving_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid),
    platform.receiving_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
    platform.sku_match(uuid,uuid,uuid,uuid,text) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0013_catalogue_requests")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION platform.receiving_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid),
                    platform.receiving_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
                    platform.sku_match(uuid,uuid,uuid,uuid,text)
            """,
        )
    ]
