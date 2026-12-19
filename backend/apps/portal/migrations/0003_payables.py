from django.db import migrations

SQL = r"""
-- Widen the action whitelist atomically. Validate the superset before retiring
-- the old check. Keep every key, fingerprint, result and immutable row intact.
ALTER TABLE platform.retail_commands ADD CONSTRAINT retail_command_actions
    CHECK (action IN ('product','warehouse','receipt','checkout','resolve',
                      'invoice','supplier_payment','supplier_credit'));
ALTER TABLE platform.retail_commands DROP CONSTRAINT retail_commands_action_check;

CREATE FUNCTION platform.payable_review(
    actor uuid, session_version uuid, org uuid, request uuid,
    bucket text, term text, start_at integer, selected uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; zone text;
BEGIN
    PERFORM platform.retail_authorize(actor,session_version,org,request);
    SELECT timezone INTO STRICT zone FROM tenancy.organizations WHERE id=org;
    -- One snapshot for the page, its totals and the detail. Never net a
    -- supplier recoverable against a different supplier's invoice.
    WITH bills AS (
        SELECT g.id,g.purchase_order_id,g.delivery_reference,g.received_at,
               s.name AS supplier,s.code,w.name AS warehouse,p.currency_code,
               p.payment_term_days,g.merchandise_total::text AS merchandise,
               (g.invoice_expected-g.merchandise_total)::text AS supplier_expenses,
               (g.inventory_total-g.invoice_expected)::text AS independent_expenses,
               g.invoice_expected::text AS expected,i.id AS invoice_id,i.invoice_reference,
               i.invoice_date,i.due_date,i.amount::text AS invoiced,
               i.paid_amount::text AS paid,i.credited_amount::text AS credited,
               i.outstanding_amount::text AS outstanding,i.supplier_recoverable::text AS recoverable,
               coalesce(i.payment_status,'unbilled') AS status,
               coalesce(i.due_date<(now() AT TIME ZONE zone)::date AND i.outstanding_amount>0,false) AS overdue
        FROM commerce_procurement.receipt_position g
        JOIN commerce_procurement.purchase_orders p ON p.organization_id=org AND p.id=g.purchase_order_id
        JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=p.supplier_id
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=p.warehouse_id
        LEFT JOIN commerce_procurement.invoice_position i ON i.organization_id=org AND i.receipt_id=g.id
        WHERE g.organization_id=org AND (selected IS NULL OR g.id=selected)
          AND strpos(lower(concat_ws(' ',s.name,s.code,g.delivery_reference,i.invoice_reference,p.id)),lower(term))>0
    ), matches AS (
        SELECT * FROM bills WHERE bucket='all' OR status=bucket
            OR (bucket='open' AND outstanding::numeric>0) OR (bucket='overdue' AND overdue)
    ), page AS (
        SELECT * FROM matches ORDER BY overdue DESC,due_date NULLS FIRST,received_at DESC,id
        LIMIT 26 OFFSET start_at
    )
    SELECT jsonb_build_object(
        'items',coalesce((SELECT jsonb_agg(page ORDER BY overdue DESC,due_date NULLS FIRST,received_at DESC,id)
                          FROM page),'[]'),
        'count',count(*),
        'unbilled',coalesce(sum(expected::numeric) FILTER (WHERE invoice_id IS NULL),0)::text,
        'outstanding',coalesce(sum(outstanding::numeric),0)::text,
        'recoverable',coalesce(sum(recoverable::numeric),0)::text
    ) INTO result FROM matches;

    IF selected IS NULL THEN RETURN result; END IF;
    IF jsonb_array_length(result->'items')<>1 THEN
        RAISE EXCEPTION 'Receipt unavailable' USING ERRCODE='42501';
    END IF;
    RETURN result || jsonb_build_object(
        'lines',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'sku',l.sku_snapshot,'quantity',r.quantity::text,'unit_cost',r.unit_cost::text,
            'amount',r.merchandise_amount::text) ORDER BY l.line_number)
            FROM commerce_procurement.goods_receipt_lines r
            JOIN commerce_procurement.purchase_order_lines l
              ON l.organization_id=org AND l.id=r.purchase_order_line_id
            WHERE r.organization_id=org AND r.receipt_id=selected),'[]'),
        'expenses',coalesce((SELECT jsonb_agg(jsonb_build_object('description',e.description,
            'amount',e.amount::text,'supplier',e.charged_by_supplier) ORDER BY e.id)
            FROM commerce_procurement.landed_expenses e
            WHERE e.organization_id=org AND e.receipt_id=selected),'[]'),
        'entries',coalesce((SELECT jsonb_agg(entries ORDER BY recorded_at,id) FROM (
            SELECT id,recorded_at AT TIME ZONE zone AS recorded_at,method,external_reference AS reference,amount::text
            FROM commerce_procurement.supplier_payments
            WHERE organization_id=org AND invoice_id=(result#>>'{items,0,invoice_id}')::uuid
            UNION ALL
            SELECT id,recorded_at AT TIME ZONE zone,'credit',credit_reference,amount::text
            FROM commerce_procurement.supplier_credits
            WHERE organization_id=org AND invoice_id=(result#>>'{items,0,invoice_id}')::uuid
        ) entries),'[]'),
        'returns',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'id',r.id,'sku',l.sku_snapshot,'quantity',r.quantity::text,
            'remaining',(r.maximum_supplier_credit-coalesce((
                SELECT sum(c.amount) FROM commerce_procurement.supplier_credits c
                WHERE c.organization_id=org AND c.purchase_return_id=r.id),0))::text)
            ORDER BY r.returned_at,r.id)
            FROM commerce_procurement.purchase_returns r
            JOIN commerce_procurement.goods_receipt_lines g ON g.organization_id=org AND g.id=r.receipt_line_id
            JOIN commerce_procurement.purchase_order_lines l ON l.organization_id=org AND l.id=g.purchase_order_line_id
            WHERE r.organization_id=org AND g.receipt_id=selected),'[]')
    );
END $$;

CREATE FUNCTION platform.payable_command(
    actor uuid, session_version uuid, org uuid, request uuid, k uuid, op text, data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    digest bytea := sha256(convert_to(data::text,'UTF8'));
    command_name text;
    posted jsonb;
    res jsonb;
    bill commerce_procurement.invoice_position%ROWTYPE;
BEGIN
    -- Same organization lock and key namespace as retail_command and resolve.
    PERFORM platform.retail_authorize(actor,session_version,org,request);
    IF k IS NULL OR jsonb_typeof(data) IS DISTINCT FROM 'object'
       OR data->'confirmed' IS DISTINCT FROM 'true'::jsonb THEN
        RAISE EXCEPTION 'Review confirmation required' USING ERRCODE='22023';
    END IF;
    CASE op
        WHEN 'invoice' THEN command_name := 'invoice.create';
        WHEN 'supplier_payment' THEN command_name := 'payment.record';
        WHEN 'supplier_credit' THEN command_name := 'credit.record';
        ELSE RAISE EXCEPTION 'Unknown payable action' USING ERRCODE='22023';
    END CASE;
    SELECT * INTO prior FROM platform.retail_commands
    WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF prior.action<>op OR prior.fingerprint<>digest THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    IF op<>'invoice' THEN
        SELECT i.* INTO bill FROM commerce_procurement.invoice_position i
        JOIN commerce_procurement.goods_receipts g ON g.organization_id=org AND g.id=i.receipt_id
        WHERE i.organization_id=org AND i.id=(data->>'invoice_id')::uuid
          AND g.purchase_order_id=(data->>'purchase_order_id')::uuid;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Invoice unavailable' USING ERRCODE='42501';
        END IF;
        IF bill.paid_amount IS DISTINCT FROM (data->>'expected_paid')::numeric
           OR bill.credited_amount IS DISTINCT FROM (data->>'expected_credited')::numeric THEN
            RAISE EXCEPTION 'Review changed invoice' USING ERRCODE='23505';
        END IF;
    END IF;
    posted := commerce_procurement.customer_command(actor,session_version,org,gen_random_uuid(),
        command_name,data-'confirmed'-'expected_paid'-'expected_credited',request);
    SELECT * INTO STRICT bill FROM commerce_procurement.invoice_position
    WHERE organization_id=org AND id=coalesce(posted->>'invoice_id',data->>'invoice_id')::uuid;
    res := jsonb_strip_nulls(jsonb_build_object(
        'action',op,'committed',true,'replayed',false,'invoice_id',bill.id,
        'payment_id',posted->>'payment_id','credit_id',posted->>'credit_id',
        'purchase_order_id',data->>'purchase_order_id','receipt_id',bill.receipt_id,
        'outstanding',bill.outstanding_amount::text,'recoverable',bill.supplier_recoverable::text));
    INSERT INTO platform.retail_commands
        (organization_id,actor_id,command_key,request_id,action,fingerprint,result)
    VALUES (org,actor,k,request,op,digest,res);
    RETURN res;
END $$;

REVOKE ALL ON FUNCTION platform.payable_review(uuid,uuid,uuid,uuid,text,text,integer,uuid),
    platform.payable_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.payable_review(uuid,uuid,uuid,uuid,text,text,integer,uuid),
    platform.payable_command(uuid,uuid,uuid,uuid,uuid,text,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0002_supplier_and_split")]
    operations = [migrations.RunSQL(sql=SQL)]
