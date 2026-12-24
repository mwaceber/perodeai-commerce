from django.db import migrations

SQL = r"""
-- Preserve the existing sale-date totals. Record payment-day, statement-day,
-- current debt and posting-date data separately. Never allocate an unscoped
-- manual journal to a single branch.
CREATE FUNCTION analytics.day_review(
    actor uuid,ver uuid,org uuid,request uuid,trading_date date,branch uuid,start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; zone text; start_time timestamptz; end_time timestamptz;
BEGIN
    result := analytics.trading_day(actor,ver,org,request,trading_date,branch,start_at);
    PERFORM commerce_finance.authorize(actor,ver,org,request,'finance.read');
    PERFORM commerce_procurement.require_permission(actor,ver,org,'procurement.cost',request);
    zone := result->>'timezone';
    start_time := trading_date::timestamp AT TIME ZONE zone;
    end_time := (trading_date+1)::timestamp AT TIME ZONE zone;
    WITH entries AS (
        SELECT e.entry_type,e.method,e.amount,s.receipt_number,
            m.order_id AS matched, o.id AS online,platform.bill_state(org,o.id) AS provider_state
        FROM commerce_sales.payment_entries e
        JOIN commerce_sales.sales s ON s.organization_id=org AND s.id=e.sale_id
        LEFT JOIN platform.online_orders o ON o.organization_id=org AND o.sale_id=s.id
        LEFT JOIN platform.shop_settlements m ON m.organization_id=org AND m.order_id=o.id
            AND m.method=e.method AND m.reference=e.external_reference AND e.entry_type='payment'
        WHERE e.organization_id=org AND e.occurred_at>=start_time AND e.occurred_at<end_time
          AND (branch IS NULL OR s.branch_id=branch)
    ), matches AS (
        SELECT m.gross,m.net,m.fee,platform.bill_state(org,m.order_id) AS provider_state
        FROM platform.shop_settlements m
        JOIN platform.online_orders o ON o.organization_id=org AND o.id=m.order_id
        JOIN commerce_sales.sales s ON s.organization_id=org AND s.id=o.sale_id
        WHERE m.organization_id=org AND m.settled_on=trading_date AND (branch IS NULL OR s.branch_id=branch)
    ), bills AS (
        SELECT g.id,g.received_at,g.inventory_total-g.merchandise_total AS landed,
               i.outstanding_amount,i.supplier_recoverable,i.id AS invoice_id
        FROM commerce_procurement.receipt_position g
        JOIN commerce_procurement.purchase_orders p ON p.organization_id=org AND p.id=g.purchase_order_id
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=p.warehouse_id
        LEFT JOIN commerce_procurement.invoice_position i ON i.organization_id=org AND i.receipt_id=g.id
        WHERE g.organization_id=org AND (branch IS NULL OR w.branch_id=branch)
    ), ledger AS (
        SELECT l.debit,l.credit,j.posting_date,l.code,a.classification
        FROM commerce_finance.journals j
        JOIN commerce_finance.lines l ON l.organization_id=org AND l.journal_id=j.id
        JOIN commerce_finance.accounts a ON a.organization_id=org AND a.code=l.code
        WHERE branch IS NULL AND j.organization_id=org AND j.posting_date<=trading_date
    )
    SELECT result || jsonb_build_object(
        'tender_on_date',(SELECT jsonb_build_object(
            'cash',coalesce(sum(amount) FILTER(WHERE entry_type='payment' AND method='cash'),0)::text,
            'electronic',coalesce(sum(amount) FILTER(WHERE entry_type='payment' AND method<>'cash'),0)::text,
            'refunds',coalesce(sum(amount) FILTER(WHERE entry_type='refund'),0)::text,
            'provider_confirmed_orders',count(DISTINCT online) FILTER(WHERE entry_type='payment'
                AND provider_state IN ('SUCCESS','SETTLED')),
            'provider_returns',count(DISTINCT online) FILTER(WHERE entry_type='payment'
                AND provider_state IN ('REFUNDED','REVERSED','credited')),
            'unmatched_store_payments',count(*) FILTER(WHERE entry_type='payment' AND online IS NOT NULL
                AND method IN ('mobile_money','bank_transfer') AND matched IS NULL)
        ) FROM entries),
        'payment_exceptions',coalesce((SELECT jsonb_agg(x) FROM (
            SELECT 'S-'||lpad(receipt_number::text,12,'0') AS receipt,
                matched IS NULL AS unmatched,coalesce(provider_state IN ('REFUNDED','REVERSED','credited'),false) AS returned
            FROM entries WHERE entry_type='payment' AND online IS NOT NULL
              AND method IN ('mobile_money','bank_transfer') AND
              (matched IS NULL OR provider_state IN ('REFUNDED','REVERSED','credited'))
            ORDER BY receipt_number DESC,method LIMIT 20
        ) x),'[]'),
        'statements_on_date',(SELECT jsonb_build_object(
            'matches',count(*),'gross',coalesce(sum(gross),0)::text,
            'fees',coalesce(sum(fee),0)::text,'net',coalesce(sum(net),0)::text,
            'returned',count(*) FILTER(WHERE provider_state IN ('REFUNDED','REVERSED','credited'))
        ) FROM matches),
        'supplier_position',(SELECT jsonb_build_object(
            'outstanding',coalesce(sum(outstanding_amount),0)::text,
            'recoverable',coalesce(sum(supplier_recoverable),0)::text,
            'unbilled',count(*) FILTER(WHERE invoice_id IS NULL),
            'landed_on_date',coalesce(sum(landed) FILTER(WHERE received_at>=start_time AND received_at<end_time),0)::text
        ) FROM bills),
        'customer_position',(SELECT jsonb_build_object(
            'outstanding',coalesce(sum(outstanding_amount),0)::text,
            'refundable',coalesce(sum(refund_due),0)::text
        ) FROM commerce_sales.sale_position WHERE organization_id=org AND status='completed'
            AND (branch IS NULL OR branch_id=branch)),
        'books',(SELECT jsonb_build_object(
            'enabled_at',b.enabled_at,'closed_through',b.closed_through,
            'period_closed',coalesce(b.closed_through>=trading_date,false),
            'debits',coalesce((SELECT sum(debit) FROM ledger),0)::text,
            'credits',coalesce((SELECT sum(credit) FROM ledger),0)::text,
            'other_expenses',coalesce((SELECT sum(debit-credit) FROM ledger WHERE posting_date=trading_date
                AND classification='expense' AND code<>'COGS'),0)::text,
            'reconciliation_exceptions',(SELECT count(*) FROM commerce_finance.reconciliation WHERE organization_id=org)
        ) FROM commerce_finance.books b WHERE b.organization_id=org AND branch IS NULL)
    ) INTO result;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION analytics.day_review(uuid,uuid,uuid,uuid,date,uuid,integer)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.day_review(uuid,uuid,uuid,uuid,date,uuid,integer) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("insights", "0003_trading_day"),
        ("portal", "0014_receiving"),
    ]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION analytics.day_review(uuid,uuid,uuid,uuid,date,uuid,integer)",
        )
    ]
