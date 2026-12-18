from django.db import migrations

SQL = r"""
-- Signed amounts have positive debits and negative credits. All monetary
-- facts come from posted commercial rows, never from the HTTP request.
CREATE FUNCTION commerce_finance.tender(method text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
    SELECT CASE method WHEN 'cash' THEN 'CASH' WHEN 'mobile_money' THEN 'MOBILE'
        WHEN 'bank_transfer' THEN 'BANK' WHEN 'card' THEN 'CARD' END
$$;

CREATE VIEW commerce_finance.source_amounts WITH (security_invoker=true) AS
SELECT organization_id, 'sale.complete'::text AS source, id AS source_id,
    completed_at AS occurred_at, currency_code AS currency,
    jsonb_build_object('AR',net_amount,'SALES',-net_amount,
                       'COGS',original_cogs,'INVENTORY',-original_cogs) AS amounts
FROM commerce_sales.sale_summary WHERE status = 'completed'
UNION ALL
SELECT p.organization_id,'sale.' || p.entry_type || '.record',p.id,p.occurred_at,
    s.currency_code,jsonb_build_object(
        commerce_finance.tender(p.method),CASE WHEN p.entry_type='payment' THEN p.amount ELSE -p.amount END,
        'AR',CASE WHEN p.entry_type='payment' THEN -p.amount ELSE p.amount END)
FROM commerce_sales.payment_entries p JOIN commerce_sales.sales s
    ON s.organization_id=p.organization_id AND s.id=p.sale_id
UNION ALL
SELECT r.organization_id,'sale.return.record',r.id,r.occurred_at,s.currency_code,
    jsonb_build_object('AR',-credit_amount,'SALES',credit_amount,
                       'INVENTORY',cogs_reversed,'COGS',-cogs_reversed)
FROM commerce_sales.sale_returns r JOIN commerce_sales.sales s
    ON s.organization_id=r.organization_id AND s.id=r.sale_id
UNION ALL
SELECT g.organization_id,'purchase.receipt.create',g.id,received_at,o.currency_code,
    jsonb_build_object('INVENTORY',inventory_total,'GRNI',-invoice_expected,
                       'FREIGHT',invoice_expected-inventory_total)
FROM commerce_procurement.receipt_position g JOIN commerce_procurement.purchase_orders o
    ON o.organization_id=g.organization_id AND o.id=g.purchase_order_id
UNION ALL
SELECT organization_id,'purchase.invoice.create',id,created_at,currency_code,
    jsonb_build_object('GRNI',amount,'AP',-amount)
FROM commerce_procurement.supplier_invoices
UNION ALL
SELECT p.organization_id,'purchase.payment.record',p.id,p.recorded_at,i.currency_code,
    jsonb_build_object('AP',p.amount,commerce_finance.tender(p.method),-p.amount)
FROM commerce_procurement.supplier_payments p JOIN commerce_procurement.supplier_invoices i
    ON i.organization_id=p.organization_id AND i.id=p.invoice_id
UNION ALL
SELECT r.organization_id,'purchase.return.create',r.id,r.returned_at,o.currency_code,
    jsonb_build_object('SUPPLIER_RETURNS',inventory_value_removed,'INVENTORY',-inventory_value_removed)
FROM commerce_procurement.purchase_returns r JOIN commerce_procurement.goods_receipt_lines l
    ON l.organization_id=r.organization_id AND l.id=r.receipt_line_id
JOIN commerce_procurement.purchase_orders o
    ON o.organization_id=l.organization_id AND o.id=l.purchase_order_id
UNION ALL
SELECT c.organization_id,'purchase.credit.record',c.id,c.recorded_at,i.currency_code,
    jsonb_build_object('AP',c.amount,'SUPPLIER_RETURNS',-c.amount)
FROM commerce_procurement.supplier_credits c JOIN commerce_procurement.supplier_invoices i
    ON i.organization_id=c.organization_id AND i.id=c.invoice_id
UNION ALL
-- Sales and purchasing movements already have a commercial source above.
-- Transfers change warehouse allocation only. Other stock changes clear
-- to a separate account for documented owner reclassification.
SELECT op.organization_id,'stock.' || op.operation_type,op.id,op.occurred_at,b.currency,
    jsonb_build_object('INVENTORY',m.value_delta,'STOCK_ADJUSTMENTS',-m.value_delta)
FROM commerce_inventory.inventory_operations op
JOIN commerce_finance.books b USING (organization_id)
JOIN commerce_inventory.stock_movements m
    ON m.organization_id=op.organization_id AND m.operation_id=op.id
WHERE op.operation_type IN ('receipt','issue','consume','adjustment','correction.reverse');

CREATE FUNCTION commerce_finance.post_event() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    org uuid := NEW.organization_id;
    kind text;
    entity uuid;
    fact commerce_finance.source_amounts%ROWTYPE;
    items jsonb;
    zone text;
BEGIN
    SELECT o.timezone INTO zone FROM commerce_finance.books b
    JOIN tenancy.organizations o ON o.id = b.organization_id WHERE b.organization_id = org;
    IF NOT FOUND THEN RETURN NEW; END IF;

    IF TG_TABLE_NAME = 'sale_events' THEN
        kind := 'sale.' || NEW.event_type;
        entity := NEW.entity_id;
    ELSIF TG_TABLE_NAME = 'procurement_commands' THEN
        kind := 'purchase.' || NEW.action;
        entity := (NEW.result_payload->>(split_part(NEW.action,'.',1) || '_id'))::uuid;
    ELSE
        kind := 'stock.' || NEW.operation_type;
        entity := NEW.id;
    END IF;

    SELECT * INTO STRICT fact FROM commerce_finance.source_amounts
    WHERE organization_id = org AND source = kind AND source_id = entity;
    SELECT jsonb_agg(jsonb_build_object('code',key,
        'debit',greatest(value::numeric,0),'credit',greatest(-value::numeric,0))
        ORDER BY key) INTO items FROM jsonb_each_text(fact.amounts)
    WHERE value::numeric <> 0;
    -- Free goods with zero carrying cost have no financial effect.
    IF items IS NOT NULL THEN
        PERFORM commerce_finance.post(org,NEW.actor_principal_id,NEW.request_id,
            kind,entity,kind || ' ' || entity,(fact.occurred_at AT TIME ZONE zone)::date,
            fact.currency,items);
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER finance_sales AFTER INSERT ON commerce_sales.sale_events
FOR EACH ROW WHEN (NEW.event_type IN ('complete','payment.record','return.record','refund.record'))
EXECUTE FUNCTION commerce_finance.post_event();

CREATE TRIGGER finance_purchases AFTER UPDATE OF result_payload ON commerce_procurement.procurement_commands
FOR EACH ROW WHEN (OLD.result_payload IS NULL AND NEW.result_payload IS NOT NULL AND
    NEW.action IN ('receipt.create','invoice.create','payment.record','return.create','credit.record'))
EXECUTE FUNCTION commerce_finance.post_event();

CREATE TRIGGER finance_stock AFTER UPDATE OF result_payload ON commerce_inventory.inventory_operations
FOR EACH ROW WHEN (OLD.result_payload IS NULL AND NEW.result_payload IS NOT NULL AND
    NEW.operation_type IN ('receipt','issue','consume','adjustment','correction.reverse'))
EXECUTE FUNCTION commerce_finance.post_event();

-- Compare individual source/account deltas, including absent and extra postings.
CREATE VIEW commerce_finance.reconciliation WITH (security_invoker=true) AS
WITH expected AS (
    SELECT f.organization_id,f.source,f.source_id,x.key AS code,x.value::numeric AS delta
    FROM commerce_finance.source_amounts f
    JOIN commerce_finance.books b USING (organization_id)
    CROSS JOIN LATERAL jsonb_each_text(f.amounts) x
    WHERE f.occurred_at >= b.enabled_at AND x.value::numeric <> 0
), observed AS (
    SELECT j.organization_id,j.source,j.source_id,l.code,l.debit-l.credit AS delta
    FROM commerce_finance.journals j JOIN commerce_finance.lines l
        ON l.organization_id=j.organization_id AND l.journal_id=j.id
    WHERE j.source NOT IN ('post','reverse')
)
SELECT organization_id,source,source_id,code,e.delta AS expected_delta,a.delta AS posted_delta
FROM expected e FULL JOIN observed a USING (organization_id,source,source_id,code)
WHERE e.delta IS DISTINCT FROM a.delta;

REVOKE ALL ON commerce_finance.source_amounts,commerce_finance.reconciliation
    FROM PUBLIC, perodeai_app, perodeai_worker, perodeai_tenant_operator;
REVOKE ALL ON FUNCTION commerce_finance.post_event(),commerce_finance.tender(text)
    FROM PUBLIC, perodeai_app, perodeai_worker, perodeai_tenant_operator;
"""


class Migration(migrations.Migration):
    dependencies = [("accounting", "0001_ledger")]
    operations = [migrations.RunSQL(sql=SQL)]
