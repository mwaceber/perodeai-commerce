from django.db import migrations

SQL = r"""
-- Authorize every page and detail request independently. Search is literal,
-- including wildcard characters. The 26th row indicates another page.
CREATE FUNCTION platform.retail_lookup(
    actor uuid, session_version uuid, org uuid, request uuid,
    resource text, term text, start_at integer, selected uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE rows_json jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,session_version,org,request);
    CASE resource
    WHEN 'customers' THEN
        SELECT jsonb_agg(matches) INTO rows_json FROM (
            SELECT id,display_name,external_reference FROM commerce_crm.customers
            WHERE organization_id=org AND (
                strpos(lower(display_name),lower(term))>0
                OR strpos(lower(external_reference),lower(term))>0)
            ORDER BY (lower(external_reference)=lower(term)) DESC NULLS LAST,
                     lower(display_name),id LIMIT 26 OFFSET start_at
        ) matches;
    WHEN 'orders' THEN
        SELECT jsonb_agg(matches) INTO rows_json FROM (
            SELECT p.id,s.name AS supplier,s.code,w.name AS warehouse,w.code AS warehouse_code,
                   p.expected_delivery_date,p.status
            FROM commerce_procurement.purchase_orders p
            JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=p.supplier_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=p.warehouse_id
            WHERE p.organization_id=org AND p.status IN ('ordered','partially_received')
              AND strpos(lower(concat_ws(' ',p.id,s.name,s.code,w.name,w.code)),lower(term))>0
            ORDER BY p.expected_delivery_date,p.id LIMIT 26 OFFSET start_at
        ) matches;
    WHEN 'lines' THEN
        SELECT jsonb_agg(matches) INTO rows_json FROM (
            SELECT l.id,l.sku_snapshot AS sku,l.description_snapshot AS description,v.unit_code,
                   l.unreceived_quantity::text AS remaining,l.unit_cost::text AS unit_cost,
                   coalesce((SELECT jsonb_agg(jsonb_build_object('id',b.id,'name',b.lot_code)
                                             ORDER BY b.lot_code,b.id)
                       FROM commerce_inventory.inventory_items i
                       JOIN commerce_inventory.inventory_lots b ON b.organization_id=org AND b.item_id=i.id
                       WHERE i.organization_id=org AND i.variant_id=l.variant_id
                         AND commerce_inventory.lot_is_eligible(org,b.id)), '[]') AS lots
            FROM commerce_procurement.order_line_position l
            JOIN commerce_procurement.purchase_orders p ON p.organization_id=org AND p.id=l.purchase_order_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=l.variant_id
            WHERE l.organization_id=org AND l.purchase_order_id=selected
              AND p.status IN ('ordered','partially_received') AND l.unreceived_quantity>0
            ORDER BY l.line_number
        ) matches;
    ELSE RAISE EXCEPTION 'Unknown lookup' USING ERRCODE='22023';
    END CASE;
    RETURN coalesce(rows_json,'[]');
END $$;

REVOKE ALL ON FUNCTION platform.retail_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.retail_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid)
    TO perodeai_app;

-- Keep the existing ACL, key namespace and normalized single-payment fingerprints.
CREATE OR REPLACE FUNCTION platform.retail_command(
    actor uuid, session_version uuid, org uuid, request uuid, k uuid, op text, data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    digest bytea := sha256(convert_to(data::text,'UTF8'));
    res jsonb;
    product uuid;
    variant uuid;
    sale uuid;
    total numeric;
    tenders jsonb;
    location uuid;
BEGIN
    PERFORM platform.retail_authorize(actor,session_version,org,request);
    IF k IS NULL OR data IS NULL OR jsonb_typeof(data) <> 'object' THEN
        RAISE EXCEPTION 'Invalid retail command' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands
    WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF op <> 'resolve' AND (prior.action<>op OR prior.fingerprint<>digest) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;

    CASE op
    WHEN 'resolve' THEN
        -- The original request might still be in transit. Seal the unused key
        -- before reporting absence so a late arrival cannot post afterward.
        res := jsonb_build_object('committed',false);
    WHEN 'product' THEN
        res := commerce_catalog.customer_write(actor,session_version,org,'product.create',NULL,
            jsonb_build_object('name',data->>'name'),request);
        product := (res->>'id')::uuid;
        res := commerce_catalog.customer_write(actor,session_version,org,'variant.create',NULL,
            jsonb_build_object('product_id',product,'sku',data->>'sku',
                               'name',data->>'variant','unit_code',data->>'unit_code'),request);
        variant := (res->>'id')::uuid;
        PERFORM commerce_catalog.customer_write(actor,session_version,org,'price.create',variant,
            jsonb_build_object('selling_price',data->>'price','expected_revision',0,
                               'reason','Initial retail price'),request);
        PERFORM commerce_catalog.customer_write(actor,session_version,org,'variant.status',variant,
            '{"status":"active","expected_version":1}',request);
        PERFORM commerce_catalog.customer_write(actor,session_version,org,'product.status',product,
            '{"status":"active","expected_version":1}',request);
        res := commerce_inventory.customer_command(actor,session_version,org,gen_random_uuid(),
            'item.create',jsonb_build_object('variant_id',variant,'tracking_mode','none'),request);
        res := jsonb_build_object('product_id',product,'variant_id',variant,'sku',data->>'sku',
                                  'lot_id',res->>'default_lot_id');
    WHEN 'warehouse','receipt' THEN
        IF op='receipt' AND data ? 'purchase_order_id' THEN
            res := commerce_procurement.customer_command(actor,session_version,org,gen_random_uuid(),
                'receipt.create',data,request);
            res := jsonb_build_object('receipt_id',res->>'receipt_id',
                                      'purchase_order_id',data->>'purchase_order_id');
        ELSE
            res := commerce_inventory.customer_command(actor,session_version,org,gen_random_uuid(),
                CASE WHEN op='warehouse' THEN 'warehouse.create' ELSE 'receipt' END,data,request);
            res := jsonb_build_object('operation_id',res->>'operation_id','warehouse_id',res->>'warehouse_id');
        END IF;
    WHEN 'checkout' THEN
        tenders := coalesce(data->'payments',jsonb_build_array(jsonb_build_object(
            'method',data->>'method','amount',data->>'payment_amount',
            'external_reference',data->>'external_reference')));
        IF data->'confirmed' IS DISTINCT FROM 'true'::jsonb
           OR jsonb_typeof(tenders)<>'array' OR jsonb_array_length(tenders) NOT BETWEEN 1 AND 20
           OR EXISTS (SELECT FROM jsonb_array_elements(tenders) t
                      WHERE coalesce((t->>'amount')::numeric,0)<=0) THEN
            RAISE EXCEPTION 'Confirmed tender required' USING ERRCODE='22023';
        END IF;
        location := (data->>'warehouse_id')::uuid;
        res := commerce_sales.customer_command(actor,session_version,org,gen_random_uuid(),
            'draft.create',jsonb_build_object('warehouse_id',location,'customer_id',data->>'customer_id',
                'lines',(SELECT jsonb_agg(jsonb_build_object('lot_id',x->>'lot_id','quantity',x->>'quantity')
                          ORDER BY n) FROM jsonb_array_elements(data->'lines') WITH ORDINALITY t(x,n))),request);
        sale := (res->>'sale_id')::uuid;
        SELECT s.net_amount INTO STRICT total FROM commerce_sales.sales s
            WHERE s.organization_id=org AND s.id=sale;
        IF total IS DISTINCT FROM (
            SELECT sum((t->>'amount')::numeric) FROM jsonb_array_elements(tenders) t
        ) OR EXISTS (
            SELECT FROM commerce_sales.sale_lines l
            WHERE l.organization_id=org AND l.sale_id=sale AND
                l.unit_price IS DISTINCT FROM
                (data->'lines'->(l.line_number-1)->>'unit_price')::numeric
        ) THEN
            RAISE EXCEPTION 'Price or amount changed' USING ERRCODE='23505';
        END IF;
        PERFORM commerce_sales.customer_command(actor,session_version,org,gen_random_uuid(),
            'confirm',jsonb_build_object('sale_id',sale),request);
        res := commerce_sales.customer_command(actor,session_version,org,gen_random_uuid(),
            'complete',jsonb_build_object('sale_id',sale,'payments',tenders),request);
        res := jsonb_build_object('sale_id',sale,'receipt_number',res->>'receipt_number',
                                  'total',total::text,'payment_count',jsonb_array_length(tenders));
    ELSE RAISE EXCEPTION 'Unknown retail command' USING ERRCODE='22023';
    END CASE;

    res := res || jsonb_build_object('action',op,'committed',op <> 'resolve','replayed',false);
    INSERT INTO platform.retail_commands
        (organization_id,actor_id,command_key,request_id,action,fingerprint,result)
    VALUES (org,actor,k,request,op,digest,res);
    RETURN res;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("portal", "0001_retail"),
        ("procurement", "0004_commercial_guards"),
    ]
    operations = [migrations.RunSQL(sql=SQL)]
