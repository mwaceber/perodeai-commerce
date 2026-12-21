from django.db import migrations

SQL = r"""
CREATE TABLE platform.bill_checks (
    organization_id uuid NOT NULL,
    order_id uuid NOT NULL,
    state text NOT NULL CHECK (state IN ('SUCCESS','SETTLED','REVERSED','REFUNDED','credited')),
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (organization_id,order_id,state),
    FOREIGN KEY (organization_id,order_id) REFERENCES platform.online_orders(organization_id,id)
);
ALTER TABLE platform.bill_checks ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.bill_checks FORCE ROW LEVEL SECURITY;
CREATE POLICY owner_only ON platform.bill_checks TO perodeai_owner USING(true) WITH CHECK(true);
REVOKE ALL ON platform.bill_checks FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.bill_checks
    FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();

-- Terminal evidence always wins, even when concurrent lookups finish out of order.
CREATE FUNCTION platform.bill_state(org uuid,oid uuid) RETURNS text
LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    SELECT state FROM platform.bill_checks WHERE organization_id=org AND order_id=oid
    ORDER BY array_position(ARRAY['credited','REVERSED','REFUNDED','SETTLED','SUCCESS'],state) LIMIT 1
$$;
CREATE FUNCTION platform.guard_handover() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF NEW.state IN ('ready','dispatched','fulfilled') AND NEW.state<>OLD.state AND
       platform.bill_state(NEW.organization_id,NEW.id) IN ('REVERSED','REFUNDED','credited') THEN
        RAISE EXCEPTION 'Funds returned' USING ERRCODE='23505';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER handover_guard BEFORE UPDATE OF state ON platform.online_orders
    FOR EACH ROW EXECUTE FUNCTION platform.guard_handover();

CREATE FUNCTION platform.bill_review(actor uuid,ver uuid,org uuid,request uuid,section text,start_at int,oid uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    IF section='watch' THEN
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT b.id,platform.bill_state(org,b.id) AS provider_status,b.total::text,b.currency,
                p.refund_due::text,b.receipt_id AS receipt
            FROM (SELECT o.*, 'S-'||lpad(s.receipt_number::text,12,'0') AS receipt_id
                  FROM platform.online_orders o JOIN commerce_sales.sales s
                    ON s.organization_id=org AND s.id=o.sale_id WHERE o.organization_id=org) b
            JOIN commerce_sales.sale_position p ON p.organization_id=org AND p.id=b.sale_id
            WHERE b.bill_number IS NOT NULL AND p.total_paid=b.total
              AND (oid IS NULL OR b.id=oid)
            ORDER BY b.id LIMIT 51 OFFSET start_at
        ) x;
    ELSIF section='fiscal' THEN
        -- oid is a sale UUID here. Use the original snapshots, never current catalogue prices.
        SELECT jsonb_build_object('sale_id',s.id,'seller',o.display_name,'currency',s.currency_code,
            'sale_date',(s.completed_at AT TIME ZONE o.timezone)::date,
            'receipt','S-'||lpad(s.receipt_number::text,12,'0'),'total',s.net_amount::text,
            'credit',p.return_credit::text,'fiscal_reference',b.fiscal_reference,
            'lines',(SELECT jsonb_agg(jsonb_build_object('line',l.line_number,'sku',l.sku,
                'description',l.product_name||' · '||l.variant_name,'quantity',l.quantity::text,
                'unit',l.unit_code,'price',l.unit_price::text,'total',l.net_amount::text) ORDER BY l.line_number)
                FROM commerce_sales.sale_lines l WHERE l.organization_id=org AND l.sale_id=s.id))
        INTO result FROM commerce_sales.sales s JOIN tenancy.organizations o ON o.id=org
        JOIN commerce_sales.sale_position p ON p.organization_id=org AND p.id=s.id
        LEFT JOIN platform.online_orders b ON b.organization_id=org AND b.sale_id=s.id
        WHERE s.organization_id=org AND s.id=oid AND s.status='completed';
        IF NOT FOUND THEN RAISE EXCEPTION 'Sale unavailable' USING ERRCODE='42501'; END IF;
    ELSE
        SELECT jsonb_agg(item||jsonb_build_object('provider_status',platform.bill_state(org,(item->>'id')::uuid)) ORDER BY n)
        INTO result FROM jsonb_array_elements(platform.shop_read(actor,ver,org,request,section,start_at,oid))
             WITH ORDINALITY AS t(item,n);
    END IF;
    RETURN coalesce(result,'[]');
END $$;

CREATE FUNCTION platform.bill_command(actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb,evidence jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    oid uuid:=(data->>'order_id')::uuid;
    prior platform.retail_commands%ROWTYPE;
    digest bytea:=sha256(convert_to(jsonb_build_array('bill',op,data)::text,'UTF8'));
    item record;
    observed text:=evidence->>'status';
    result jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    IF data->'confirmed' IS DISTINCT FROM 'true'::jsonb OR k IS NULL THEN
        RAISE EXCEPTION 'Confirm first' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF prior.fingerprint<>digest THEN RAISE EXCEPTION 'Changed retry' USING ERRCODE='23505'; END IF;
        RETURN prior.result||'{"replayed":true}'::jsonb;
    END IF;
    SELECT b.bill_number,b.total,b.sale_id,p.id,p.external_reference,s.refund_due INTO item
    FROM platform.online_orders b
    JOIN commerce_sales.payment_entries p ON p.organization_id=org AND p.sale_id=b.sale_id
    JOIN commerce_sales.sale_position s ON s.organization_id=org AND s.id=b.sale_id
    WHERE b.organization_id=org AND b.id=oid AND b.bill_number IS NOT NULL AND b.currency='TZS'
        AND p.entry_type='payment' AND p.amount=b.total AND p.method IN ('mobile_money','bank_transfer')
    FOR UPDATE OF b;
    IF NOT FOUND THEN RAISE EXCEPTION 'No matching collection' USING ERRCODE='42501'; END IF;
    IF op='sync' AND evidence IS NULL THEN
        RETURN jsonb_build_object('reference',item.bill_number,'payment',item.external_reference,'amount',item.total::text);
    ELSIF op='sync' AND observed IN ('SUCCESS','SETTLED','REFUNDED','REVERSED')
        AND evidence->>'payment'=item.external_reference AND evidence->>'reference'=item.bill_number
        AND evidence->>'currency'='TZS' AND (evidence->>'amount')::numeric=item.total THEN
        NULL;
    ELSIF op='reverse' AND platform.bill_state(org,oid) IN ('REVERSED','REFUNDED')
            AND item.refund_due=item.total THEN
        IF tenancy.require_customer_org_role(actor,ver,org,request)<>'owner' THEN
            RAISE EXCEPTION 'Owner required' USING ERRCODE='42501';
        END IF;
        PERFORM commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'refund.record',
            jsonb_build_object('sale_id',item.sale_id,'original_payment_id',item.id,
                'external_reference','REV-'||item.bill_number,'amount',item.total::text,
                'reason','Provider returned funds after original collection'),request);
        observed:='credited';
    ELSE RAISE EXCEPTION 'Review provider and return credit' USING ERRCODE='23505'; END IF;
    INSERT INTO platform.bill_checks(organization_id,order_id,state,actor_id,request_id)
        VALUES(org,oid,observed,actor,request) ON CONFLICT DO NOTHING;
    result:=jsonb_build_object('action','shop_'||op,'committed',true,'replayed',false,'order_id',oid,
                               'provider_status',platform.bill_state(org,oid));
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,result);
    RETURN result;
END $$;

REVOKE ALL ON FUNCTION platform.guard_handover(),platform.bill_state(uuid,uuid),
    platform.bill_review(uuid,uuid,uuid,uuid,text,int,uuid),
    platform.bill_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.bill_review(uuid,uuid,uuid,uuid,text,int,uuid),
    platform.bill_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0005_store")]
    operations = [migrations.RunSQL(sql=SQL)]
