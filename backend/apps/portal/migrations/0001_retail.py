from django.db import migrations

SQL = r"""
-- Serialize resolution and all child operations on the same organization row
-- as the domain commands. Store a digest instead of duplicating tender details.
CREATE TABLE platform.retail_commands (
    organization_id uuid NOT NULL REFERENCES tenancy.organizations,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    command_key uuid NOT NULL,
    request_id uuid NOT NULL,
    action text NOT NULL CHECK (action IN ('product','warehouse','receipt','checkout','resolve')),
    fingerprint bytea NOT NULL,
    result jsonb NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (organization_id, actor_id, command_key)
);
ALTER TABLE platform.retail_commands ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.retail_commands FORCE ROW LEVEL SECURITY;
CREATE POLICY retail_owner ON platform.retail_commands TO perodeai_owner
    USING (true) WITH CHECK (true);
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.retail_commands
FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();

CREATE FUNCTION platform.retail_authorize(actor uuid, session_version uuid, org uuid, request uuid)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF tenancy.require_customer_org_role(actor,session_version,org,request)
        NOT IN ('owner','admin') THEN
        RAISE EXCEPTION 'Retail access denied' USING ERRCODE='42501';
    END IF;
END $$;

CREATE FUNCTION platform.retail_command(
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
        res := commerce_inventory.customer_command(actor,session_version,org,gen_random_uuid(),
            CASE WHEN op='warehouse' THEN 'warehouse.create' ELSE 'receipt' END,data,request);
        res := jsonb_build_object('operation_id',res->>'operation_id','warehouse_id',res->>'warehouse_id');
    WHEN 'checkout' THEN
        IF data->'confirmed' IS DISTINCT FROM 'true'::jsonb
           OR (data->>'payment_amount')::numeric IS NULL
           OR (data->>'payment_amount')::numeric <= 0 THEN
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
        IF total <> (data->>'payment_amount')::numeric OR EXISTS (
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
            'complete',jsonb_build_object('sale_id',sale,'payments',jsonb_build_array(
                jsonb_build_object('method',data->>'method','amount',total::text,
                    'external_reference',data->>'external_reference'))),request);
        res := jsonb_build_object('sale_id',sale,'receipt_number',res->>'receipt_number',
                                  'total',total::text);
    ELSE RAISE EXCEPTION 'Unknown retail command' USING ERRCODE='22023';
    END CASE;

    res := res || jsonb_build_object('action',op,'committed',op <> 'resolve','replayed',false);
    INSERT INTO platform.retail_commands
        (organization_id,actor_id,command_key,request_id,action,fingerprint,result)
    VALUES (org,actor,k,request,op,digest,res);
    RETURN res;
END $$;

CREATE FUNCTION platform.retail_options(
    actor uuid, session_version uuid, org uuid, request uuid, location uuid, term text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE res jsonb; currency text;
BEGIN
    PERFORM platform.retail_authorize(actor,session_version,org,request);
    SELECT base_currency INTO currency FROM tenancy.organizations WHERE id=org;
    IF location IS NOT NULL THEN
        PERFORM commerce_inventory.require_warehouse(org,actor,location);
    END IF;
    SELECT jsonb_build_object(
        'currency',currency,'scale',commerce_sales.currency_scale(currency),
        'branches',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'name',name) ORDER BY name,id)
            FROM tenancy.branches WHERE organization_id=org AND status='active'),'[]'),
        'warehouses',coalesce((SELECT jsonb_agg(jsonb_build_object('id',w.id,
            'name',b.name || ' · ' || w.name || ' (' || w.code || ')') ORDER BY w.name,w.id)
            FROM commerce_inventory.warehouses w JOIN tenancy.branches b
              ON b.organization_id=w.organization_id AND b.id=w.branch_id
            WHERE w.organization_id=org AND w.is_active AND b.status='active'),'[]'),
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
            LEFT JOIN commerce_inventory.stock_balances s ON s.organization_id=org AND s.lot_id=l.id
                AND s.warehouse_id=location
            WHERE location IS NOT NULL AND l.organization_id=org
                AND (term='' OR strpos(lower(p.name || ' ' || v.sku || ' ' || v.name || ' ' || l.lot_code),lower(term))>0)
                AND commerce_inventory.lot_is_eligible(org,l.id)
            ORDER BY (v.sku=upper(term)) DESC,p.name,v.sku,l.id LIMIT 101
        ) items),'[]')
    ) INTO res;
    RETURN res;
END $$;

REVOKE ALL ON platform.retail_commands FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
REVOKE ALL ON FUNCTION platform.retail_authorize(uuid,uuid,uuid,uuid),
    platform.retail_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
    platform.retail_options(uuid,uuid,uuid,uuid,uuid,text)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.retail_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
    platform.retail_options(uuid,uuid,uuid,uuid,uuid,text) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("insights", "0001_features"),
        ("accounting", "0003_deferred_authority"),
    ]
    operations = [migrations.RunSQL(sql=SQL)]
