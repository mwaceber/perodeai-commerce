from django.db import migrations

SQL = r"""
-- Keep proposals and decisions in the same immutable command log as their
-- outcomes. Approval creates a normal stocktake in the same transaction.
CREATE UNIQUE INDEX retail_count_reference ON platform.retail_commands
    (organization_id, (result->>'action'), (result->>'proposal_id'))
    WHERE result->>'action' IN ('propose_count','review_count');

CREATE FUNCTION platform.branch_stock_command(
    actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    role_name text;
    prior platform.retail_commands%ROWTYPE;
    proposal platform.retail_commands%ROWTYPE;
    digest bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
    location uuid; destination uuid; lot uuid; qty numeric; revision bigint;
    delta numeric; res jsonb; body jsonb;
BEGIN
    -- Takes the same organization lock as stock movements and membership changes.
    role_name := tenancy.require_customer_org_role(actor,ver,org,request);
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF op='counter_resolve' AND coalesce(prior.result->>'action','') NOT IN ('propose_count','branch_transfer') THEN
        RETURN platform.reviewed_sale(actor,ver,org,request,k,op,data);
    END IF;
    IF op='review_count' THEN
        PERFORM platform.retail_authorize(actor,ver,org,request);
        PERFORM commerce_inventory.require_permission(actor,ver,org,'inventory.adjust',request);
    ELSIF role_name='manager' AND op IN ('propose_count','branch_transfer','counter_resolve') THEN
        PERFORM commerce_inventory.require_permission(actor,ver,org,'inventory.read',request);
    ELSE
        RAISE EXCEPTION 'Invalid role' USING ERRCODE='42501';
    END IF;
    IF k IS NULL OR (op<>'counter_resolve' AND data->'confirmed' IS DISTINCT FROM 'true'::jsonb) THEN
        RAISE EXCEPTION 'Confirmation required' USING ERRCODE='22023';
    END IF;
    IF prior.command_key IS NOT NULL THEN
        IF op<>'counter_resolve' AND (prior.action<>'commercial' OR prior.fingerprint IS DISTINCT FROM digest) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        PERFORM commerce_inventory.require_warehouse(org,actor,(prior.result->>'warehouse_id')::uuid);
        IF prior.result->>'action'='branch_transfer' THEN
            PERFORM commerce_inventory.require_warehouse(org,actor,(prior.result->>'destination_warehouse_id')::uuid);
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    IF nullif(btrim(data->>'reason'),'') IS NULL OR length(data->>'reason')>1000 THEN
        RAISE EXCEPTION 'Reason required' USING ERRCODE='22023';
    END IF;
    IF op='review_count' THEN
        SELECT * INTO proposal FROM platform.retail_commands c
            WHERE c.organization_id=org AND c.result->>'action'='propose_count'
              AND c.result->>'proposal_id'=data->>'proposal_id';
        IF NOT FOUND OR proposal.actor_id=actor THEN
            RAISE EXCEPTION 'Independent review required' USING ERRCODE='42501';
        END IF;
        IF EXISTS (SELECT FROM platform.retail_commands c WHERE c.organization_id=org
            AND c.result->>'action'='review_count' AND c.result->>'proposal_id'=data->>'proposal_id') THEN
            RAISE EXCEPTION 'Already reviewed' USING ERRCODE='23505';
        END IF;
        body := proposal.result;
    ELSE
        body := data;
    END IF;
    location := (body->>'warehouse_id')::uuid;
    lot := (body->>'lot_id')::uuid;
    PERFORM commerce_inventory.require_warehouse(org,actor,location);
    IF NOT EXISTS (SELECT FROM commerce_inventory.inventory_lots WHERE organization_id=org AND id=lot) THEN
        RAISE EXCEPTION 'Invalid lot' USING ERRCODE='42501';
    END IF;
    SELECT on_hand,version INTO qty,revision FROM commerce_inventory.stock_balances
        WHERE organization_id=org AND warehouse_id=location AND lot_id=lot FOR UPDATE;
    qty := coalesce(qty,0);
    revision := coalesce(revision,0);
    IF NOT (op='review_count' AND data->>'decision' IS NOT DISTINCT FROM 'reject') AND
        (qty IS DISTINCT FROM (body->>'expected_on_hand')::numeric
         OR revision IS DISTINCT FROM (body->>'balance_version')::bigint) THEN
        RAISE EXCEPTION 'Review stock again' USING ERRCODE='23505';
    END IF;
    IF op='branch_transfer' THEN
        destination := (data->>'destination_warehouse_id')::uuid;
        PERFORM commerce_inventory.require_warehouse(org,actor,destination);
        res := commerce_inventory.customer_command(actor,ver,org,gen_random_uuid(),'transfer',
            data-'confirmed'-'expected_on_hand'-'balance_version',request);
        res := jsonb_build_object('operation_id',res->>'operation_id',
            'destination_warehouse_id',destination,'quantity',data->>'quantity');
    ELSIF op='propose_count' THEN
        IF NOT commerce_inventory.lot_is_eligible(org,lot) OR data->>'counted' IS NULL
            OR (data->>'counted')::numeric<0 OR scale((data->>'counted')::numeric)>6 THEN
            RAISE EXCEPTION 'Invalid count' USING ERRCODE='22023';
        END IF;
        delta := (data->>'counted')::numeric-qty;
        res := jsonb_build_object('proposal_id',gen_random_uuid(),'counted',data->>'counted',
            'variance',delta::text,'expected_on_hand',qty::text,'balance_version',revision::text);
    ELSE
        delta := (body->>'variance')::numeric;
        IF data->>'decision'='approve' THEN
            IF (delta>0) IS DISTINCT FROM (data->>'unit_cost' IS NOT NULL) THEN
                RAISE EXCEPTION 'Check additional unit cost' USING ERRCODE='22023';
            END IF;
            res := platform.operations_command(actor,ver,org,request,gen_random_uuid(),'stocktake',
                jsonb_build_object('confirmed',true,'warehouse_id',location,'lot_id',lot,
                    'counted',body->>'counted','expected_on_hand',qty::text,
                    'unit_cost',data->>'unit_cost','reason',data->>'reason'),'{}');
            res := jsonb_build_object('operation_id',res->>'operation_id','variance',delta::text);
        ELSIF data->>'decision'='reject' AND data->>'unit_cost' IS NULL THEN
            res := '{}';
        ELSE
            RAISE EXCEPTION 'Invalid decision' USING ERRCODE='22023';
        END IF;
        res := res || jsonb_build_object('proposal_id',body->>'proposal_id','decision',data->>'decision');
    END IF;
    res := jsonb_strip_nulls(res || jsonb_build_object('action',op,'committed',true,'replayed',false,
        'warehouse_id',location,'lot_id',lot,'reason',data->>'reason'));
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,res);
    RETURN res;
END $$;

CREATE FUNCTION platform.branch_stock_read(
    actor uuid,ver uuid,org uuid,request uuid,resource text,target uuid,term text,start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; role_name text;
BEGIN
    role_name := tenancy.require_customer_org_role(actor,ver,org,request);
    IF resource='proposals' THEN
        PERFORM platform.retail_authorize(actor,ver,org,request);
        PERFORM commerce_inventory.require_permission(actor,ver,org,'inventory.adjust',request);
    ELSIF role_name='manager' AND resource IN ('branch_stock','branch_history') THEN
        PERFORM commerce_inventory.require_permission(actor,ver,org,'inventory.read',request);
    ELSE
        RAISE EXCEPTION 'Access denied' USING ERRCODE='42501';
    END IF;
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000 OR term IS NULL OR length(term)>128 THEN
        RAISE EXCEPTION 'Invalid filters' USING ERRCODE='22023';
    END IF;
    IF resource='branch_stock' THEN
        PERFORM commerce_inventory.require_warehouse(org,actor,target);
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT l.id,l.lot_code,v.sku,v.unit_code,p.name,coalesce(s.on_hand,0)::text AS on_hand,
                   coalesce(s.reserved,0)::text AS reserved,coalesce(s.version,0)::text AS balance_version
            FROM commerce_inventory.inventory_lots l
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=l.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
            JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
            LEFT JOIN commerce_inventory.stock_balances s ON s.organization_id=org AND s.lot_id=l.id AND s.warehouse_id=target
            WHERE l.organization_id=org AND commerce_inventory.lot_is_eligible(org,l.id)
                AND strpos(lower(concat_ws(' ',v.sku,p.name,l.lot_code)),lower(term))>0
            ORDER BY v.sku,l.lot_code,l.id LIMIT 51 OFFSET start_at
        ) x;
    ELSE
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT coalesce(c.result->>'proposal_id',c.result->>'operation_id') AS id,
                c.recorded_at,c.actor_id,w.name AS warehouse,d.name AS destination,v.sku,v.unit_code,l.lot_code,
                c.result->>'reason' AS reason,c.result->>'counted' AS counted,c.result->>'variance' AS variance,
                c.result->>'expected_on_hand' AS expected_on_hand,
                c.result->>'balance_version' IS DISTINCT FROM coalesce(s.version,0)::text AS stale,
                r.result->>'decision' AS decision,r.actor_id AS reviewer,r.result->>'reason' AS review_reason,
                coalesce(c.result->>'operation_id',r.result->>'operation_id') AS operation_id,
                (SELECT jsonb_agg(jsonb_build_object('id',m.id,'quantity',m.quantity_delta::text,
                    'warehouse',mw.name,'code',mw.code) ORDER BY m.quantity_delta)
                    FROM commerce_inventory.stock_movements m
                    JOIN commerce_inventory.warehouses mw ON mw.organization_id=org AND mw.id=m.warehouse_id
                    WHERE m.organization_id=org AND m.operation_id=coalesce(c.result->>'operation_id',
                        r.result->>'operation_id')::uuid) AS legs
            FROM platform.retail_commands c
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=(c.result->>'warehouse_id')::uuid
            JOIN commerce_inventory.inventory_lots l ON l.organization_id=org AND l.id=(c.result->>'lot_id')::uuid
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=l.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
            LEFT JOIN commerce_inventory.warehouses d ON d.organization_id=org AND d.id=(c.result->>'destination_warehouse_id')::uuid
            LEFT JOIN commerce_inventory.stock_balances s ON s.organization_id=org AND s.lot_id=l.id AND s.warehouse_id=w.id
            LEFT JOIN platform.retail_commands r ON r.organization_id=org AND r.result->>'action'='review_count'
                AND r.result->>'proposal_id'=c.result->>'proposal_id'
            WHERE c.organization_id=org AND c.result->>'action' IN ('propose_count','branch_transfer')
              AND ((resource='proposals' AND c.result->>'action'='propose_count')
                OR (resource='branch_history' AND c.actor_id=actor))
              AND commerce_inventory.has_branch_access(org,actor,w.branch_id)
              AND (c.result->>'action'<>'branch_transfer' OR commerce_inventory.has_branch_access(org,actor,d.branch_id))
              AND strpos(lower(concat_ws(' ',v.sku,w.name,d.name,l.lot_code,c.result->>'reason',
                    c.result->>'proposal_id',c.result->>'operation_id')),lower(term))>0
            ORDER BY (r.actor_id IS NULL) DESC,c.recorded_at DESC,c.command_key LIMIT 51 OFFSET start_at
        ) x;
    END IF;
    RETURN coalesce(result,'[]'::jsonb);
END $$;

REVOKE ALL ON FUNCTION platform.branch_stock_read(uuid,uuid,uuid,uuid,text,uuid,text,integer),
    platform.branch_stock_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.branch_stock_read(uuid,uuid,uuid,uuid,text,uuid,text,integer),
    platform.branch_stock_command(uuid,uuid,uuid,uuid,uuid,text,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0011_catalogue")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION platform.branch_stock_read(uuid,uuid,uuid,uuid,text,uuid,text,integer),
                    platform.branch_stock_command(uuid,uuid,uuid,uuid,uuid,text,jsonb);
                DROP INDEX platform.retail_count_reference;
            """,
        )
    ]
