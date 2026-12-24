from django.db import migrations

SQL = r"""
-- Separate command so an existing full-tender key can never become credit.
CREATE FUNCTION platform.reviewed_sale(
    actor uuid, ver uuid, org uuid, request uuid, k uuid, op text, data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    fingerprint_value bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
    res jsonb; sale uuid; total numeric; paid numeric;
    counter boolean := op IN ('counter_checkout','counter_partial_checkout',
                              'counter_customer_invoice','counter_resolve');
    location uuid := (data->>'warehouse_id')::uuid;
    tender jsonb := coalesce(data->'payments','[]'::jsonb);
BEGIN
    IF counter THEN
        PERFORM commerce_sales.require_permission(actor,ver,org,'sales.write',request);
    ELSE
        PERFORM platform.retail_authorize(actor,ver,org,request);
    END IF;
    IF k IS NULL OR op IS NULL OR (NOT counter AND op <> 'partial_checkout')
       OR jsonb_typeof(data) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'Invalid command' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        -- A previous management command must never surface after a role change.
        IF counter AND prior.action <> 'resolve' THEN
            IF prior.result->>'counter' IS DISTINCT FROM 'true' THEN
                RAISE EXCEPTION 'Unavailable request' USING ERRCODE='42501';
            END IF;
            PERFORM commerce_inventory.require_warehouse(org,actor,
                (prior.result->>'warehouse_id')::uuid,false);
        END IF;
        IF op <> 'counter_resolve' AND
            (prior.action<>'commercial' OR prior.fingerprint<>fingerprint_value) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    IF op='counter_resolve' THEN
        res := '{"committed":false,"action":"resolve","replayed":false}'::jsonb;
        INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
            VALUES(org,actor,k,request,'resolve',fingerprint_value,res);
        RETURN res;
    END IF;
    IF data->'confirmed' IS DISTINCT FROM 'true'::jsonb OR location IS NULL
        OR data->>'total' IS NULL OR (data->>'total')::numeric<=0
        OR (op<>'counter_checkout' AND data->>'customer_id' IS NULL)
        OR jsonb_typeof(tender) <> 'array' OR jsonb_array_length(tender)>20 THEN
        RAISE EXCEPTION 'Confirmed sale required' USING ERRCODE='22023';
    END IF;
    PERFORM commerce_inventory.require_warehouse(org,actor,location);
    SELECT coalesce(sum((p->>'amount')::numeric),0) INTO paid FROM jsonb_array_elements(tender) p;
    IF (op='counter_checkout' AND paid<>(data->>'total')::numeric)
        OR (op='counter_customer_invoice' AND jsonb_array_length(tender)<>0)
        OR (op IN ('partial_checkout','counter_partial_checkout') AND
            (paid<=0 OR paid>=(data->>'total')::numeric)) THEN
        RAISE EXCEPTION 'Incorrect tender for sale type' USING ERRCODE='22023';
    END IF;
    res := commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'draft.create',
        jsonb_build_object('warehouse_id',data->>'warehouse_id','customer_id',data->>'customer_id',
            'lines',(SELECT jsonb_agg(x-'unit_price' ORDER BY n)
                FROM jsonb_array_elements(data->'lines') WITH ORDINALITY t(x,n))),request);
    sale := (res->>'sale_id')::uuid;
    SELECT s.net_amount INTO STRICT total FROM commerce_sales.sales s
        WHERE s.organization_id=org AND s.id=sale;
    IF total IS DISTINCT FROM (data->>'total')::numeric OR EXISTS (
        SELECT FROM commerce_sales.sale_lines l WHERE l.organization_id=org AND l.sale_id=sale
          AND l.unit_price IS DISTINCT FROM (data->'lines'->(l.line_number-1)->>'unit_price')::numeric
    ) THEN
        RAISE EXCEPTION 'Reviewed prices changed' USING ERRCODE='23505';
    END IF;
    PERFORM commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'confirm',
        jsonb_build_object('sale_id',sale),request);
    res := commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'complete',
        jsonb_build_object('sale_id',sale,'payments',tender),request);
    res := jsonb_build_object('action',regexp_replace(op,'^counter_',''),'committed',true,'replayed',false,
        'sale_id',sale,'receipt_number',res->>'receipt_number','total',total::text,
        'outstanding',(total-paid)::text,'payment_count',jsonb_array_length(tender));
    IF counter THEN
        res := res || jsonb_build_object('counter',true,'warehouse_id',location);
    END IF;
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',fingerprint_value,res);
    RETURN res;
END $$;
REVOKE ALL ON FUNCTION platform.reviewed_sale(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.reviewed_sale(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0006_reconciliation")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION platform.reviewed_sale(uuid,uuid,uuid,uuid,uuid,text,jsonb)",
        )
    ]
