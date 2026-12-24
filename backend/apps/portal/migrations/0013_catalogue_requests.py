from django.db import migrations

SQL = r"""
-- Proposed costs never appear in the generic command result, even on recovery.
CREATE TABLE platform.catalogue_requests (
    organization_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    branch_id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    sku text NOT NULL CHECK (sku ~ '^[A-Z0-9][A-Z0-9._-]{0,79}$'),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 200),
    variant text NOT NULL CHECK (length(btrim(variant)) BETWEEN 1 AND 200),
    unit_code text NOT NULL CHECK (length(unit_code) BETWEEN 1 AND 8),
    price numeric(18,4) NOT NULL CHECK (price>0 AND price<>'NaN'::numeric),
    acquisition_cost numeric(18,4) NOT NULL CHECK (acquisition_cost>=0 AND acquisition_cost<>'NaN'::numeric),
    supplier_code text NOT NULL CHECK (supplier_code ~ '^[A-Z0-9][A-Z0-9_-]{0,79}$'),
    supplier_name text CHECK (length(btrim(supplier_name)) BETWEEN 1 AND 200),
    expected_lead_days int CHECK (expected_lead_days BETWEEN 0 AND 365),
    payment_term_days int CHECK (payment_term_days BETWEEN 0 AND 365),
    warehouse_code text NOT NULL CHECK (warehouse_code ~ '^[A-Z0-9][A-Z0-9_-]{0,63}$'),
    warehouse_name text CHECK (length(btrim(warehouse_name)) BETWEEN 1 AND 200),
    PRIMARY KEY (organization_id,id),
    FOREIGN KEY (organization_id,branch_id) REFERENCES tenancy.branches(organization_id,id),
    CHECK ((supplier_name IS NULL)=(expected_lead_days IS NULL)
       AND (supplier_name IS NULL)=(payment_term_days IS NULL))
);
ALTER TABLE platform.catalogue_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.catalogue_requests FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogue_owner ON platform.catalogue_requests TO perodeai_owner USING(true) WITH CHECK(true);
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.catalogue_requests
    FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();
REVOKE ALL ON platform.catalogue_requests FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
CREATE INDEX catalogue_request_queue ON platform.catalogue_requests (organization_id,requested_at DESC,id);
CREATE UNIQUE INDEX catalogue_decision ON platform.retail_commands(organization_id,(result->>'catalogue_request_id'))
    WHERE result->>'action'='review_product';

CREATE FUNCTION platform.catalogue_queue(
    actor uuid,ver uuid,org uuid,request uuid,resource text,term text,start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; role_name text;
BEGIN
    role_name := tenancy.require_customer_org_role(actor,ver,org,request);
    IF term IS NULL OR length(term)>128 OR start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 THEN
        RAISE EXCEPTION 'Invalid filters' USING ERRCODE='22023';
    END IF;
    IF resource='catalogue_branches' AND role_name='manager' THEN
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT b.id,b.name,b.code FROM tenancy.branches b WHERE b.organization_id=org AND b.status='active'
              AND commerce_inventory.has_branch_access(org,actor,b.id)
              AND strpos(lower(concat_ws(' ',b.code,b.name)),lower(term))>0
            ORDER BY b.name,b.id LIMIT 51 OFFSET start_at
        ) x;
    ELSIF (resource='product_requests' AND role_name='owner')
       OR (resource='my_products' AND role_name='manager') THEN
        IF role_name='owner' THEN
            PERFORM commerce_catalog.require_permission(actor,ver,org,'catalog.cost.read',request);
        END IF;
        SELECT jsonb_agg(jsonb_strip_nulls(to_jsonb(x))) INTO result FROM (
            SELECT q.id,q.actor_id,q.requested_at,b.name AS branch,b.code AS branch_code,
                q.sku,q.name,q.variant,q.unit_code,q.price::text,
                CASE WHEN role_name='owner' THEN q.acquisition_cost::text END AS acquisition_cost,
                q.warehouse_code,q.warehouse_name,q.supplier_code,q.supplier_name,
                q.expected_lead_days,q.payment_term_days,
                c.result->>'decision' AS decision,c.result->>'reason' AS reason,c.actor_id AS reviewer,
                b.status='active' AND EXISTS (
                    SELECT FROM tenancy.memberships m WHERE m.organization_id=org AND m.principal_id=q.actor_id
                    AND m.status='active' AND m.role_code='manager'
                    AND commerce_inventory.has_branch_access(org,q.actor_id,b.id)
                ) AS eligible
            FROM platform.catalogue_requests q
            JOIN tenancy.branches b ON b.organization_id=org AND b.id=q.branch_id
            LEFT JOIN platform.retail_commands c ON c.organization_id=org AND c.result->>'action'='review_product'
                AND c.result->>'catalogue_request_id'=q.id::text
            WHERE q.organization_id=org AND (role_name='owner' OR
                (q.actor_id=actor AND b.status='active' AND commerce_inventory.has_branch_access(org,actor,b.id)))
              AND strpos(lower(concat_ws(' ',q.sku,q.name,q.variant,b.name,q.supplier_code,q.warehouse_code)),lower(term))>0
            ORDER BY (c.actor_id IS NULL) DESC,q.requested_at DESC,q.id LIMIT 51 OFFSET start_at
        ) x;
    ELSE
        RAISE EXCEPTION 'Access denied' USING ERRCODE='42501';
    END IF;
    RETURN coalesce(result,'[]'::jsonb);
END $$;

-- Private helper. Only the authorized decision below may invoke this path.
CREATE FUNCTION platform.activate_product(
    actor uuid,ver uuid,org uuid,request uuid,q platform.catalogue_requests
) RETURNS jsonb LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE supplier uuid; location uuid; product uuid; variant uuid; result jsonb;
BEGIN
    IF q.warehouse_name IS NULL THEN
        SELECT id INTO location FROM commerce_inventory.warehouses WHERE organization_id=org
            AND code=q.warehouse_code AND branch_id=q.branch_id AND is_active;
        IF NOT FOUND THEN RAISE EXCEPTION 'Warehouse unavailable' USING ERRCODE='23505'; END IF;
    ELSE
        result := platform.retail_command(actor,ver,org,request,gen_random_uuid(),'warehouse',
            jsonb_build_object('branch_id',q.branch_id,'code',q.warehouse_code,'name',q.warehouse_name,
                'warehouse_type','retail'));
        location := (result->>'warehouse_id')::uuid;
    END IF;
    PERFORM commerce_inventory.require_warehouse(org,q.actor_id,location);
    IF q.supplier_name IS NULL THEN
        SELECT s.id INTO supplier FROM commerce_catalog.suppliers s
        JOIN commerce_procurement.supplier_profiles p ON p.organization_id=org AND p.supplier_id=s.id
        WHERE s.organization_id=org AND s.code=q.supplier_code AND s.is_active AND p.purchasing_enabled;
        IF NOT FOUND THEN RAISE EXCEPTION 'Supplier unavailable' USING ERRCODE='23505'; END IF;
    ELSE
        result := platform.operations_command(actor,ver,org,request,gen_random_uuid(),'supplier_create',
            jsonb_build_object('confirmed',true,'name',q.supplier_name,'code',q.supplier_code,
                'payment_term_days',q.payment_term_days,'expected_lead_days',q.expected_lead_days,
                'purchasing_enabled',true),'{}');
        supplier := (result->>'supplier_id')::uuid;
    END IF;
    result := commerce_catalog.customer_write(actor,ver,org,'product.create',NULL,
        jsonb_build_object('name',q.name),request);
    product := (result->>'id')::uuid;
    result := commerce_catalog.customer_write(actor,ver,org,'variant.create',NULL,
        jsonb_build_object('product_id',product,'sku',q.sku,'name',q.variant,'unit_code',q.unit_code),request);
    variant := (result->>'id')::uuid;
    PERFORM commerce_catalog.customer_write(actor,ver,org,'price.create',variant,
        jsonb_build_object('selling_price',q.price,'acquisition_cost',q.acquisition_cost,
            'expected_revision',0,'reason','Approved catalogue request '||q.id),request);
    PERFORM commerce_catalog.customer_write(actor,ver,org,'supplier.link',NULL,
        jsonb_build_object('supplier_id',supplier,'variant_id',variant,'is_preferred',true),request);
    PERFORM commerce_catalog.customer_write(actor,ver,org,'variant.status',variant,
        '{"status":"active","expected_version":1}',request);
    PERFORM commerce_catalog.customer_write(actor,ver,org,'product.status',product,
        '{"status":"active","expected_version":1}',request);
    result := commerce_inventory.customer_command(actor,ver,org,gen_random_uuid(),
        'item.create',jsonb_build_object('variant_id',variant,'tracking_mode','none'),request);
    RETURN jsonb_build_object('product_id',product,'variant_id',variant,'warehouse_id',location,
        'supplier_id',supplier,'lot_id',result->>'default_lot_id');
END $$;
REVOKE ALL ON FUNCTION platform.activate_product(uuid,uuid,uuid,uuid,platform.catalogue_requests)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION platform.product_request_command(
    actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE role_name text; prior platform.retail_commands%ROWTYPE; q platform.catalogue_requests%ROWTYPE;
    digest bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
    res jsonb := '{}'; branch uuid;
BEGIN
    role_name := tenancy.require_customer_org_role(actor,ver,org,request);
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF op='counter_resolve' AND prior.result->>'action' IS DISTINCT FROM 'propose_product' THEN
        RETURN platform.branch_stock_command(actor,ver,org,request,k,op,data);
    END IF;
    IF op='review_product' AND role_name='owner' THEN
        PERFORM commerce_catalog.require_permission(actor,ver,org,'catalog.cost.read',request);
    ELSIF op IN ('propose_product','counter_resolve') AND role_name='manager' THEN
        branch := coalesce(prior.result->>'branch_id',data->>'branch_id')::uuid;
        IF NOT commerce_inventory.has_branch_access(org,actor,branch) OR NOT EXISTS (
            SELECT FROM tenancy.branches WHERE organization_id=org AND id=branch AND status='active'
        ) THEN RAISE EXCEPTION 'Branch unavailable' USING ERRCODE='42501'; END IF;
    ELSE
        RAISE EXCEPTION 'Access denied' USING ERRCODE='42501';
    END IF;
    IF k IS NULL OR (op<>'counter_resolve' AND data->'confirmed' IS DISTINCT FROM 'true'::jsonb) THEN
        RAISE EXCEPTION 'Confirmation required' USING ERRCODE='22023';
    END IF;
    IF prior.command_key IS NOT NULL THEN
        IF op<>'counter_resolve' AND (prior.action<>'commercial' OR prior.fingerprint IS DISTINCT FROM digest) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    IF op='propose_product' THEN
        INSERT INTO platform.catalogue_requests(organization_id,branch_id,actor_id,sku,name,variant,
            unit_code,price,acquisition_cost,supplier_code,supplier_name,expected_lead_days,payment_term_days,
            warehouse_code,warehouse_name)
        VALUES(org,branch,actor,data->>'sku',data->>'name',data->>'variant',data->>'unit_code',
            (data->>'price')::numeric,(data->>'acquisition_cost')::numeric,data->>'supplier_code',
            data->>'supplier_name',(data->>'expected_lead_days')::integer,(data->>'payment_term_days')::integer,
            data->>'warehouse_code',data->>'warehouse_name') RETURNING * INTO q;
    ELSE
        SELECT * INTO q FROM platform.catalogue_requests
            WHERE organization_id=org AND id=(data->>'catalogue_request_id')::uuid;
        IF NOT FOUND OR q.actor_id=actor THEN
            RAISE EXCEPTION 'Independent review required' USING ERRCODE='42501';
        END IF;
        IF EXISTS (SELECT FROM platform.retail_commands WHERE organization_id=org AND result->>'action'='review_product'
            AND result->>'catalogue_request_id'=q.id::text) THEN
            RAISE EXCEPTION 'Already reviewed' USING ERRCODE='23505';
        END IF;
        IF nullif(btrim(data->>'reason'),'') IS NULL OR length(data->>'reason')>500 THEN
            RAISE EXCEPTION 'Reason required' USING ERRCODE='22023';
        END IF;
        IF data->>'decision'='approve' THEN
            IF NOT commerce_inventory.has_branch_access(org,q.actor_id,q.branch_id) OR NOT EXISTS (
                SELECT FROM tenancy.memberships m JOIN tenancy.branches b ON b.organization_id=org AND b.id=q.branch_id
                WHERE m.organization_id=org AND m.principal_id=q.actor_id AND m.status='active'
                  AND m.role_code='manager' AND b.status='active'
            ) THEN RAISE EXCEPTION 'Assignment changed' USING ERRCODE='23505'; END IF;
            res := platform.activate_product(actor,ver,org,request,q);
        ELSIF data->>'decision' IS DISTINCT FROM 'reject' THEN
            RAISE EXCEPTION 'Invalid decision' USING ERRCODE='22023';
        END IF;
        res := res || jsonb_build_object('decision',data->>'decision','reason',data->>'reason');
    END IF;
    res := res || jsonb_build_object('action',op,'committed',true,'replayed',false,
        'catalogue_request_id',q.id,'sku',q.sku,'branch_id',q.branch_id);
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,res);
    RETURN res;
END $$;

REVOKE ALL ON FUNCTION platform.catalogue_queue(uuid,uuid,uuid,uuid,text,text,integer),
    platform.product_request_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.catalogue_queue(uuid,uuid,uuid,uuid,text,text,integer),
    platform.product_request_command(uuid,uuid,uuid,uuid,uuid,text,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0012_branch_stock")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DO $$ BEGIN
                    IF EXISTS (SELECT FROM platform.catalogue_requests) THEN
                        RAISE EXCEPTION 'Retain catalogue request history';
                    END IF;
                END $$;
                DROP FUNCTION platform.catalogue_queue(uuid,uuid,uuid,uuid,text,text,integer),
                    platform.product_request_command(uuid,uuid,uuid,uuid,uuid,text,jsonb),
                    platform.activate_product(uuid,uuid,uuid,uuid,platform.catalogue_requests);
                DROP INDEX platform.catalogue_decision;
                DROP TABLE platform.catalogue_requests;
            """,
        )
    ]
