from django.db import migrations

SQL = r"""
-- Keep the same actor/tenant key register, including its late-request seals.
ALTER TABLE platform.retail_commands ADD CONSTRAINT retail_operations_actions
    CHECK (action IN ('product','warehouse','receipt','checkout','resolve',
                      'invoice','supplier_payment','supplier_credit','commercial'));
ALTER TABLE platform.retail_commands DROP CONSTRAINT retail_command_actions;

CREATE TABLE platform.customer_reviews (
    organization_id uuid NOT NULL,
    customer_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision>0),
    enrolled boolean NOT NULL,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (organization_id,customer_id,revision),
    FOREIGN KEY (organization_id,customer_id) REFERENCES commerce_crm.customers(organization_id,id)
);
ALTER TABLE platform.customer_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.customer_reviews FORCE ROW LEVEL SECURITY;
CREATE POLICY reviews_owner ON platform.customer_reviews TO perodeai_owner USING (true) WITH CHECK (true);
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.customer_reviews
    FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();
REVOKE ALL ON platform.customer_reviews FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION platform.operations_read(
    actor uuid, version_id uuid, org uuid, request uuid, resource text,
    target uuid, term text, start_at int, from_day date, through_day date
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE answer jsonb; zone text;
BEGIN
    PERFORM platform.retail_authorize(actor,version_id,org,request);
    SELECT timezone INTO zone FROM tenancy.organizations WHERE id=org;
    CASE resource
    WHEN 'suppliers' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT s.id,s.name,s.code,s.phone,s.email,s.is_active,s.updated_at,
                   p.payment_term_days,p.expected_lead_days,p.purchasing_enabled,p.updated_at AS terms_updated
            FROM commerce_catalog.suppliers s LEFT JOIN commerce_procurement.supplier_profiles p
              ON p.organization_id=org AND p.supplier_id=s.id
            WHERE s.organization_id=org AND strpos(lower(s.name||' '||s.code),lower(term))>0
            ORDER BY s.name,s.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'variants' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT v.id,v.sku,v.unit_code,p.name,v.name AS variant
            FROM commerce_catalog.product_variants v
            JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.variant_id=v.id
            WHERE v.organization_id=org AND p.status='active' AND v.status='active'
              AND strpos(lower(concat_ws(' ',p.name,v.name,v.sku)),lower(term))>0
            ORDER BY v.sku,v.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'orders' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT o.id,s.name AS supplier,s.code,w.name AS warehouse,o.status,o.expected_delivery_date,
                   o.ordered_merchandise_value::text AS amount,o.payment_term_days,
                   o.received_merchandise_value::text AS received_value
            FROM commerce_procurement.order_position o
            JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=o.supplier_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=o.warehouse_id
            WHERE o.organization_id=org AND strpos(lower(concat_ws(' ',s.name,s.code,o.status,o.id)),lower(term))>0
            ORDER BY o.created_at DESC,o.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'order_lines' THEN
        SELECT jsonb_agg(jsonb_build_object('sku',l.sku_snapshot,'name',l.description_snapshot,
            'quantity',l.quantity::text,'unit_cost',l.unit_cost::text,'received',l.received_quantity::text)
            ORDER BY l.line_number) INTO answer
        FROM commerce_procurement.order_line_position l
        WHERE l.organization_id=org AND l.purchase_order_id=target;
    WHEN 'deliveries' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT r.id,r.purchase_order_id,g.delivery_reference,s.name AS supplier,w.name AS warehouse,
                   l.sku_snapshot AS sku,b.lot_code,r.quantity::text,
                   (r.quantity-coalesce((SELECT sum(quantity) FROM commerce_procurement.purchase_returns
                      WHERE organization_id=org AND receipt_line_id=r.id),0))::text AS remaining
            FROM commerce_procurement.goods_receipt_lines r
            JOIN commerce_procurement.goods_receipts g ON g.organization_id=org AND g.id=r.receipt_id
            JOIN commerce_procurement.purchase_order_lines l ON l.organization_id=org AND l.id=r.purchase_order_line_id
            JOIN commerce_procurement.purchase_orders o ON o.organization_id=org AND o.id=r.purchase_order_id
            JOIN commerce_catalog.suppliers s ON s.organization_id=org AND s.id=o.supplier_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=o.warehouse_id
            JOIN commerce_inventory.inventory_lots b ON b.organization_id=org AND b.id=r.lot_id
            WHERE r.organization_id=org AND strpos(lower(concat_ws(' ',s.name,g.delivery_reference,l.sku_snapshot)),lower(term))>0
            ORDER BY g.received_at DESC,r.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'stock' THEN
        PERFORM commerce_inventory.require_warehouse(org,actor,target);
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT b.id,v.sku,v.unit_code,b.lot_code,p.name,coalesce(s.on_hand,0)::text AS on_hand,
                   coalesce(s.reserved,0)::text AS reserved
            FROM commerce_inventory.inventory_lots b
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=b.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
            JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
            LEFT JOIN commerce_inventory.stock_balances s ON s.organization_id=org AND s.lot_id=b.id AND s.warehouse_id=target
            WHERE b.organization_id=org AND strpos(lower(concat_ws(' ',v.sku,p.name,b.lot_code)),lower(term))>0
            ORDER BY v.sku,b.lot_code,b.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'counts' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT c.request_id AS id,c.recorded_at AT TIME ZONE zone AS counted_at,
                v.sku,b.lot_code,w.name AS warehouse,c.result->>'counted' AS counted,
                c.result->>'variance' AS variance,c.actor_id,c.result->>'operation_id' AS operation_id
            FROM platform.retail_commands c
            JOIN commerce_inventory.inventory_lots b ON b.organization_id=org AND b.id=(c.result->>'lot_id')::uuid
            JOIN commerce_inventory.inventory_items i ON i.organization_id=org AND i.id=b.item_id
            JOIN commerce_catalog.product_variants v ON v.organization_id=org AND v.id=i.variant_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=(c.result->>'warehouse_id')::uuid
            WHERE c.organization_id=org AND c.action='commercial' AND c.result->>'action'='stocktake'
              AND strpos(lower(concat_ws(' ',w.name,v.sku,b.lot_code)),lower(term))>0
            ORDER BY c.recorded_at DESC,c.command_key LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'customers' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT c.id,c.display_name,c.external_reference,coalesce(r.enrolled,false) AS enrolled,
                   coalesce(r.revision,0) AS revision,stats.purchases,stats.spend,stats.last_visit,stats.due
            FROM commerce_crm.customers c
            LEFT JOIN LATERAL (SELECT enrolled,revision FROM platform.customer_reviews
                WHERE organization_id=org AND customer_id=c.id ORDER BY revision DESC LIMIT 1) r ON true
            CROSS JOIN LATERAL (SELECT count(*) AS purchases,coalesce(sum(net_revenue),0)::text AS spend,
                coalesce(sum(outstanding_amount),0)::text AS due,max((completed_at AT TIME ZONE zone)::date) AS last_visit
                FROM commerce_sales.sale_position WHERE organization_id=org AND customer_id=c.id AND status='completed') stats
            WHERE c.organization_id=org AND strpos(lower(concat_ws(' ',c.display_name,c.external_reference)),lower(term))>0
            ORDER BY c.display_name,c.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'sales','receivables','refunds' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT s.id,'S-'||lpad(s.receipt_number::text,12,'0') AS number,c.display_name AS customer,
                   c.external_reference,s.net_amount::text AS amount,s.return_credit::text AS credit,
                   s.total_paid::text AS paid,s.total_refunded::text AS refunded,s.outstanding_amount::text AS due,
                   (sum(s.outstanding_amount) OVER ())::text AS total_due,
                   (sum(s.refund_due) OVER ())::text AS total_refund,
                   s.refund_due::text AS refund,(s.completed_at AT TIME ZONE zone)::date AS issued,w.name AS warehouse
            FROM commerce_sales.sale_position s
            LEFT JOIN commerce_crm.customers c ON c.organization_id=org AND c.id=s.customer_id
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=s.warehouse_id
            WHERE s.organization_id=org AND s.status='completed'
              AND (resource<>'receivables' OR s.outstanding_amount>0)
              AND (resource<>'refunds' OR s.refund_due>0)
              AND strpos(lower(concat_ws(' ',c.display_name,c.external_reference,'S-'||lpad(s.receipt_number::text,12,'0'))),lower(term))>0
            ORDER BY s.completed_at DESC,s.id LIMIT 51 OFFSET start_at
        ) x;
    WHEN 'members' THEN
        SELECT jsonb_agg(x||jsonb_build_object('updated_at',m.updated_at) ORDER BY m.principal_id)
        INTO answer FROM jsonb_array_elements(tenancy.customer_admin_read(actor,version_id,org,
            'members',51,start_at,request)) x
        JOIN tenancy.memberships m ON m.organization_id=org AND m.principal_id=(x->>'principal_id')::uuid;
    WHEN 'permissions' THEN
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT role_code,array_agg(permission_code ORDER BY permission_code) AS permissions
            FROM tenancy.role_permissions WHERE role_code IN ('admin','manager','staff','analyst')
            GROUP BY role_code ORDER BY role_code
        ) x;
    WHEN 'statements' THEN
        PERFORM commerce_finance.authorize(actor,version_id,org,request,'finance.read');
        SELECT jsonb_agg(x) INTO answer FROM (
            SELECT a.code,a.name,a.classification,
                coalesce(sum(l.debit) FILTER (WHERE j.posting_date>=from_day),0)::text AS debit,
                coalesce(sum(l.credit) FILTER (WHERE j.posting_date>=from_day),0)::text AS credit,
                coalesce(sum(l.debit-l.credit) FILTER (WHERE j.id IS NOT NULL),0)::text AS balance
            FROM commerce_finance.accounts a
            LEFT JOIN commerce_finance.lines l ON l.organization_id=org AND l.code=a.code
            LEFT JOIN commerce_finance.journals j ON j.organization_id=org AND j.id=l.journal_id AND j.posting_date<=through_day
            WHERE a.organization_id=org GROUP BY a.code,a.name,a.classification ORDER BY a.code
        ) x;
    ELSE RAISE EXCEPTION 'Unknown register' USING ERRCODE='22023';
    END CASE;
    RETURN coalesce(answer,'[]');
END $$;
"""

SQL += r"""
CREATE FUNCTION platform.operations_command(
    actor uuid, version_id uuid, org uuid, request uuid, k uuid, op text, data jsonb, delivery jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    digest bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
    body jsonb := data-'confirmed';
    res jsonb;
    ref uuid;
    role_name text;
    extra jsonb := '{}';
    qty numeric;
    delta numeric;
    rev integer;
    position_row commerce_sales.sale_position%ROWTYPE;
BEGIN
    role_name := tenancy.require_customer_org_role(actor,version_id,org,request);
    IF role_name NOT IN ('owner','admin') THEN
        RAISE EXCEPTION 'Access denied' USING ERRCODE='42501';
    END IF;
    IF k IS NULL OR data->'confirmed' IS DISTINCT FROM 'true'::jsonb THEN
        RAISE EXCEPTION 'Confirm before posting' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF prior.action<>'commercial' OR prior.fingerprint<>digest THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;

    CASE op
    WHEN 'supplier_create','supplier_edit' THEN
        ref := (body->>'supplier_id')::uuid;
        IF op='supplier_edit' THEN
            PERFORM 1 FROM commerce_catalog.suppliers s
            LEFT JOIN commerce_procurement.supplier_profiles p ON p.organization_id=org AND p.supplier_id=s.id
            WHERE s.organization_id=org AND s.id=ref AND s.updated_at=(body->>'updated_at')::timestamptz
              AND p.updated_at IS NOT DISTINCT FROM (body->>'terms_updated')::timestamptz FOR UPDATE OF s;
            IF NOT FOUND THEN RAISE EXCEPTION 'Review supplier again' USING ERRCODE='23505'; END IF;
        END IF;
        res := commerce_catalog.customer_write(actor,version_id,org,
            CASE WHEN op='supplier_create' THEN 'supplier.create' ELSE 'supplier.update' END,
            ref,body,request);
        ref := (res->>'id')::uuid;
        PERFORM commerce_procurement.customer_command(actor,version_id,org,gen_random_uuid(),
            'supplier.configure',jsonb_build_object('supplier_id',ref,
            'payment_term_days',body->'payment_term_days','expected_lead_days',body->'expected_lead_days',
            'purchasing_enabled',body->'purchasing_enabled'),request);
        res := jsonb_build_object('supplier_id',ref);
    WHEN 'order_create','order_approve','order_place','order_cancel','order_close_short','purchase_return' THEN
        IF op IN ('order_cancel','order_close_short') AND NOT EXISTS (
            SELECT FROM commerce_procurement.order_position o
            WHERE o.organization_id=org AND o.id=(body->>'purchase_order_id')::uuid
              AND o.status=body->>'expected_status'
              AND o.received_merchandise_value=(body->>'expected_received')::numeric
        ) THEN RAISE EXCEPTION 'Order changed' USING ERRCODE='23505'; END IF;
        IF op='purchase_return' THEN
            SELECT l.quantity-coalesce((SELECT sum(quantity) FROM commerce_procurement.purchase_returns
                WHERE organization_id=org AND receipt_line_id=l.id),0) INTO qty
            FROM commerce_procurement.goods_receipt_lines l
            WHERE l.organization_id=org AND l.id=(body->>'receipt_line_id')::uuid
              AND l.purchase_order_id=(body->>'purchase_order_id')::uuid;
            IF NOT FOUND THEN RAISE EXCEPTION 'Receipt unavailable' USING ERRCODE='42501'; END IF;
            IF qty IS DISTINCT FROM (body->>'expected_remaining')::numeric THEN
                RAISE EXCEPTION 'Return changed' USING ERRCODE='23505';
            END IF;
        END IF;
        res := commerce_procurement.customer_command(actor,version_id,org,gen_random_uuid(),
            CASE WHEN op='purchase_return' THEN 'return.create' ELSE 'order.'||substr(op,7) END,
            body-'expected_remaining'-'expected_status'-'expected_received',request);
    WHEN 'customer_create','customer_edit' THEN
        IF op='customer_create' THEN
            res := commerce_sales.customer_command(actor,version_id,org,gen_random_uuid(),
                'customer.create',body-'enrolled',request);
            ref := (res->>'customer_id')::uuid;
            rev := 0;
        ELSE
            ref := (body->>'customer_id')::uuid;
            SELECT coalesce(max(revision),0) INTO rev FROM platform.customer_reviews
                WHERE organization_id=org AND customer_id=ref;
            IF rev IS DISTINCT FROM (body->>'revision')::integer THEN
                RAISE EXCEPTION 'Customer changed' USING ERRCODE='23505';
            END IF;
            IF NOT commerce_sales.role_has_permission(role_name,'sales.customer') THEN
                RAISE EXCEPTION 'Access denied' USING ERRCODE='42501';
            END IF;
            UPDATE commerce_crm.customers SET display_name=body->>'display_name',
                external_reference=body->>'external_reference' WHERE organization_id=org AND id=ref;
            IF NOT FOUND THEN RAISE EXCEPTION 'Customer unavailable' USING ERRCODE='42501'; END IF;
        END IF;
        INSERT INTO platform.customer_reviews(organization_id,customer_id,revision,enrolled,actor_id,request_id)
            VALUES(org,ref,rev+1,(body->>'enrolled')::boolean,actor,request);
        res := jsonb_build_object('customer_id',ref,'revision',rev+1);
    WHEN 'transfer','adjustment','stocktake' THEN
        ref := (body->>'warehouse_id')::uuid;
        PERFORM commerce_inventory.require_warehouse(org,actor,ref);
        PERFORM 1 FROM commerce_inventory.inventory_lots WHERE organization_id=org AND id=(body->>'lot_id')::uuid;
        IF NOT FOUND THEN RAISE EXCEPTION 'Lot unavailable' USING ERRCODE='42501'; END IF;
        SELECT on_hand INTO qty FROM commerce_inventory.stock_balances
            WHERE organization_id=org AND warehouse_id=ref AND lot_id=(body->>'lot_id')::uuid FOR UPDATE;
        qty := coalesce(qty,0);
        IF qty IS DISTINCT FROM (body->>'expected_on_hand')::numeric THEN
            RAISE EXCEPTION 'Count changed' USING ERRCODE='23505';
        END IF;
        IF op='stocktake' THEN
            delta := (body->>'counted')::numeric-qty;
            body := body || jsonb_build_object('quantity',abs(delta)::text,
                'direction',CASE WHEN delta>0 THEN 'increase' ELSE 'decrease' END);
        END IF;
        res := '{}';
        IF op<>'stocktake' OR delta<>0 THEN
            res := commerce_inventory.customer_command(actor,version_id,org,gen_random_uuid(),
                CASE WHEN op='transfer' THEN 'transfer' ELSE 'adjustment' END,body-'counted'-'expected_on_hand',request);
        END IF;
        IF op='stocktake' THEN
            res := res || jsonb_build_object('warehouse_id',ref,'lot_id',body->>'lot_id',
                'counted',body->>'counted','variance',delta::text);
        END IF;
    WHEN 'customer_invoice' THEN
        IF body->>'customer_id' IS NULL THEN RAISE EXCEPTION 'Customer required' USING ERRCODE='22023'; END IF;
        res := commerce_sales.customer_command(actor,version_id,org,gen_random_uuid(),'draft.create',
            jsonb_build_object('warehouse_id',body->>'warehouse_id','customer_id',body->>'customer_id',
                'lines',(SELECT jsonb_agg(x-'unit_price' ORDER BY n)
                         FROM jsonb_array_elements(body->'lines') WITH ORDINALITY t(x,n))),request);
        ref := (res->>'sale_id')::uuid;
        IF EXISTS (SELECT FROM commerce_sales.sale_lines l WHERE l.organization_id=org AND l.sale_id=ref
            AND l.unit_price IS DISTINCT FROM (body->'lines'->(l.line_number-1)->>'unit_price')::numeric)
          OR NOT EXISTS (SELECT FROM commerce_sales.sales WHERE organization_id=org AND id=ref
            AND net_amount=(body->>'total')::numeric AND net_amount>0) THEN
            RAISE EXCEPTION 'Price changed' USING ERRCODE='23505';
        END IF;
        PERFORM commerce_sales.customer_command(actor,version_id,org,gen_random_uuid(),'confirm',
            jsonb_build_object('sale_id',ref),request);
        res := commerce_sales.customer_command(actor,version_id,org,gen_random_uuid(),'complete',
            jsonb_build_object('sale_id',ref,'payments','[]'::jsonb),request);
    WHEN 'customer_payment','customer_return','customer_refund' THEN
        SELECT * INTO position_row FROM commerce_sales.sale_position
            WHERE organization_id=org AND id=(body->>'sale_id')::uuid AND status='completed';
        IF NOT FOUND THEN RAISE EXCEPTION 'Invoice unavailable' USING ERRCODE='42501'; END IF;
        IF position_row.total_paid IS DISTINCT FROM (body->>'paid')::numeric
          OR position_row.total_refunded IS DISTINCT FROM (body->>'refunded')::numeric
          OR position_row.return_credit IS DISTINCT FROM (body->>'credit')::numeric THEN
            RAISE EXCEPTION 'Invoice changed' USING ERRCODE='23505';
        END IF;
        IF op='customer_refund' AND nullif(btrim(body->>'external_reference'),'') IS NULL AND EXISTS (
            SELECT FROM commerce_sales.payment_entries WHERE organization_id=org AND sale_id=position_row.id
                AND id=(body->>'original_payment_id')::uuid AND method<>'cash'
        ) THEN RAISE EXCEPTION 'Electronic refund reference required' USING ERRCODE='22023'; END IF;
        res := commerce_sales.customer_command(actor,version_id,org,gen_random_uuid(),
            substr(op,10)||'.record',body-'paid'-'refunded'-'credit',request);
    WHEN 'branch_create','branch_edit' THEN
        PERFORM tenancy.set_context(actor,org);
        IF op='branch_create' AND tenancy.has_permission('branch.create') THEN
            INSERT INTO tenancy.branches(organization_id,code,name)
                VALUES(org,body->>'code',body->>'name') RETURNING id INTO ref;
        ELSIF op='branch_edit' AND tenancy.can_access_branch((body->>'branch_id')::uuid,'branch.update') THEN
            UPDATE tenancy.branches SET name=body->>'name',status=body->>'status'
                WHERE organization_id=org AND id=(body->>'branch_id')::uuid
                  AND updated_at=(body->>'updated_at')::timestamptz RETURNING id INTO ref;
            IF NOT FOUND THEN RAISE EXCEPTION 'Branch changed' USING ERRCODE='23505'; END IF;
        ELSE RAISE EXCEPTION 'Branch denied' USING ERRCODE='42501';
        END IF;
        res := jsonb_build_object('branch_id',ref);
    WHEN 'member_edit' THEN
        ref := (body->>'principal_id')::uuid;
        IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org AND principal_id=ref
            AND updated_at=(body->>'updated_at')::timestamptz) THEN
            RAISE EXCEPTION 'Member changed' USING ERRCODE='23505';
        END IF;
        PERFORM tenancy.customer_manage_member(actor,version_id,org,ref,body,request);
        res := jsonb_build_object('principal_id',ref);
    WHEN 'invite' THEN
        res := tenancy.customer_invite(actor,version_id,org,body,delivery->>'membership',
            delivery->>'activation',delivery->>'password',request);
        extra := jsonb_build_object('activation_required',res->'activation_required');
        res := jsonb_build_object('invitation_id',res->>'invitation_id');
    WHEN 'invite_cancel' THEN
        ref := (body->>'invitation_id')::uuid;
        PERFORM tenancy.customer_cancel_invitation(actor,version_id,org,ref,request);
        res := jsonb_build_object('invitation_id',ref);
    ELSE RAISE EXCEPTION 'Unknown operation' USING ERRCODE='22023';
    END CASE;
    res := (res-'command_id') || jsonb_build_object('action',op,'committed',true,'replayed',false);
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,res);
    RETURN res || extra;
END $$;

REVOKE ALL ON FUNCTION platform.operations_read(uuid,uuid,uuid,uuid,text,uuid,text,int,date,date),
    platform.operations_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.operations_read(uuid,uuid,uuid,uuid,text,uuid,text,int,date,date),
    platform.operations_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0003_payables")]
    operations = [migrations.RunSQL(sql=SQL)]
