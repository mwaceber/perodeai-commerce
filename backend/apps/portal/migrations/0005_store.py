from django.db import migrations

SQL = r"""
CREATE TABLE platform.stores (
    organization_id uuid PRIMARY KEY REFERENCES tenancy.organizations,
    warehouse_id uuid NOT NULL,
    published boolean NOT NULL DEFAULT false,
    delivery boolean NOT NULL DEFAULT false,
    introduction text NOT NULL CHECK(length(introduction)<=300),
    revision int NOT NULL,
    FOREIGN KEY(organization_id,warehouse_id) REFERENCES commerce_inventory.warehouses(organization_id,id)
);

CREATE TABLE platform.campaigns (
    organization_id uuid REFERENCES platform.stores,
    code text CHECK(code ~ '^[A-Z0-9_-]{1,32}$'),
    title text NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
    active boolean NOT NULL,
    revision integer NOT NULL,
    PRIMARY KEY(organization_id,code)
);
-- Anonymous campaign counts. The session digest is scoped to a campaign,
-- never attached to order contact details and never sent to analytics.
CREATE TABLE platform.shop_events (
    organization_id uuid NOT NULL REFERENCES platform.stores,
    campaign text NOT NULL,
    kind text NOT NULL CHECK(kind IN ('view','cart')),
    visitor bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(organization_id,campaign,kind,visitor),
    FOREIGN KEY(organization_id,campaign) REFERENCES platform.campaigns(organization_id,code)
);

CREATE TABLE platform.online_orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id uuid NOT NULL REFERENCES platform.stores,
    warehouse_id uuid NOT NULL,
    ticket bytea NOT NULL,
    fingerprint bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    buyer text NOT NULL CHECK(length(buyer) BETWEEN 1 AND 100),
    phone text NOT NULL CHECK(phone ~ '^[+]?[0-9]{9,15}$'),
    address text NOT NULL CHECK(length(address)<=300),
    items jsonb NOT NULL CHECK(jsonb_array_length(items) BETWEEN 1 AND 50),
    total numeric(28,2) NOT NULL CHECK(total>0),
    currency text NOT NULL,
    campaign text,
    consent boolean NOT NULL,
    state text NOT NULL DEFAULT 'requested'
        CHECK(state IN ('requested','cancelled','accepted','ready','dispatched','fulfilled')),
    sale_id uuid,
    bill_number text,
    fiscal_reference text CHECK(length(fiscal_reference) BETWEEN 1 AND 100),
    CHECK((state IN ('requested','cancelled'))=(sale_id IS NULL)),
    CHECK(campaign IS NULL OR consent),
    FOREIGN KEY(organization_id,warehouse_id) REFERENCES commerce_inventory.warehouses(organization_id,id),
    FOREIGN KEY(organization_id,sale_id) REFERENCES commerce_sales.sales(organization_id,id),
    FOREIGN KEY(organization_id,campaign) REFERENCES platform.campaigns(organization_id,code),
    UNIQUE(organization_id,ticket), UNIQUE(organization_id,sale_id),
    UNIQUE(organization_id,fiscal_reference), UNIQUE(organization_id,id)
);
CREATE INDEX online_recent ON platform.online_orders(organization_id,created_at DESC,id);
CREATE INDEX online_campaign ON platform.online_orders(organization_id,campaign) WHERE campaign IS NOT NULL;

CREATE TABLE platform.shop_history (
    organization_id uuid NOT NULL,
    order_id uuid NOT NULL,
    actor uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    event text NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY(organization_id,order_id) REFERENCES platform.online_orders(organization_id,id)
);

CREATE TABLE platform.shop_settlements (
    organization_id uuid NOT NULL,
    order_id uuid NOT NULL,
    method text NOT NULL CHECK(method IN ('mobile_money','bank_transfer')),
    reference text NOT NULL,
    gross numeric(28,2) NOT NULL CHECK(gross>0),
    fee numeric(28,2) NOT NULL CHECK(fee>=0),
    net numeric(28,2) NOT NULL CHECK(net>=0 AND gross=fee+net),
    settled_on date NOT NULL,
    actor uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    PRIMARY KEY(organization_id,method,reference),
    FOREIGN KEY(organization_id,order_id) REFERENCES platform.online_orders(organization_id,id)
);
DO $block$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['stores','campaigns','shop_events','online_orders','shop_history','shop_settlements'] LOOP
        EXECUTE format('ALTER TABLE platform.%I ENABLE ROW LEVEL SECURITY',t);
        EXECUTE format('ALTER TABLE platform.%I FORCE ROW LEVEL SECURITY',t);
        EXECUTE format('CREATE POLICY owner_only ON platform.%I TO perodeai_owner USING(true) WITH CHECK(true)',t);
        EXECUTE format('REVOKE ALL ON platform.%I FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator',t);
    END LOOP;
END $block$;
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.shop_history
FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON platform.shop_settlements
FOR EACH ROW EXECUTE FUNCTION commerce_sales.reject_mutation();

-- One sellable lot per SKU, from the selected warehouse only.
CREATE VIEW platform.shop_offers WITH (security_invoker=true) AS
SELECT DISTINCT ON (s.organization_id,v.id)
    s.organization_id,v.id,v.sku,v.unit_code,p.name,v.name AS variant,l.id lot_id,
    price.selling_price AS price,b.available
FROM platform.stores s
JOIN tenancy.organizations o ON o.id=s.organization_id AND o.status='active'
JOIN commerce_inventory.warehouses w ON w.organization_id=o.id AND w.id=s.warehouse_id AND w.is_active
JOIN tenancy.branches br ON br.organization_id=o.id AND br.id=w.branch_id AND br.status='active'
JOIN commerce_inventory.stock_balances b ON b.organization_id=o.id AND b.warehouse_id=w.id AND b.available>0
JOIN commerce_inventory.inventory_lots l ON l.organization_id=o.id AND l.id=b.lot_id
JOIN commerce_inventory.inventory_items i ON i.organization_id=o.id AND i.id=l.item_id
JOIN commerce_catalog.product_variants v ON v.organization_id=o.id AND v.id=i.variant_id AND v.status='active'
JOIN commerce_catalog.products p ON p.organization_id=o.id AND p.id=v.product_id AND p.status='active'
JOIN LATERAL (SELECT selling_price,currency_code FROM commerce_catalog.variant_prices
    WHERE organization_id=o.id AND variant_id=v.id ORDER BY revision DESC LIMIT 1) price
    ON price.currency_code=o.base_currency AND price.selling_price>0
WHERE s.published AND commerce_inventory.lot_is_eligible(o.id,l.id)
ORDER BY s.organization_id,v.id,b.available DESC,l.expires_on,l.id;
REVOKE ALL ON platform.shop_offers FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;

CREATE FUNCTION platform.shop_public(shop text,op text,data jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    org uuid; brand text; cur text; digits int; cfg platform.stores%ROWTYPE;
    receipt platform.online_orders%ROWTYPE; offer platform.shop_offers%ROWTYPE;
    proof bytea:=sha256(convert_to(data->>'ticket','UTF8'));
    digest bytea:=sha256(convert_to((data-'ticket')::text,'UTF8'));
    code_used text; product jsonb; result jsonb; basket jsonb:='[]'; amount numeric:=0; qty numeric;
BEGIN
    SELECT id,display_name,base_currency INTO org,brand,cur FROM tenancy.organizations
    WHERE slug=shop AND status='active';
    IF NOT FOUND THEN RAISE EXCEPTION 'Unavailable' USING ERRCODE='42501'; END IF;
    IF op='order' THEN
        PERFORM 1 FROM platform.stores WHERE organization_id=org FOR UPDATE;
    END IF;
    SELECT * INTO cfg FROM platform.stores WHERE organization_id=org;
    IF op IN ('order','track') THEN
        SELECT * INTO receipt FROM platform.online_orders WHERE organization_id=org AND ticket=proof;
        IF FOUND THEN
            IF op='order' AND receipt.fingerprint<>digest THEN
                RAISE EXCEPTION 'Changed retry' USING ERRCODE='23505';
            END IF;
            RETURN jsonb_build_object('id',receipt.id,'state',receipt.state,'total',receipt.total::text,
                'currency',receipt.currency,'replayed',true,'bill_number',CASE WHEN EXISTS (SELECT FROM commerce_sales.sale_position WHERE organization_id=org AND id=receipt.sale_id AND outstanding_amount=receipt.total AND total_paid=0) THEN receipt.bill_number END,
                'due',(SELECT outstanding_amount::text FROM commerce_sales.sale_position
                       WHERE organization_id=org AND id=receipt.sale_id));
        ELSIF op='track' THEN RETURN '{"state":"unknown"}'; END IF;
    END IF;
    IF cfg.published IS NOT TRUE THEN RAISE EXCEPTION 'Unavailable' USING ERRCODE='42501'; END IF;
    digits:=commerce_sales.currency_scale(cur);
    SELECT code INTO code_used FROM platform.campaigns
        WHERE organization_id=org AND code=data->>'campaign' AND active;
    IF op='catalog' THEN
        SELECT coalesce(jsonb_agg(x),'[]') INTO result FROM (
            SELECT id,sku,name,variant,unit_code,price::text FROM platform.shop_offers
            WHERE organization_id=org AND strpos(lower(concat_ws(' ',sku,name,variant)),lower(data->>'search'))>0
            ORDER BY name,sku LIMIT 25 OFFSET (data->>'offset')::integer
        ) x;
        RETURN jsonb_build_object('name',brand,'currency',cur,'scale',digits,'delivery',cfg.delivery,
            'introduction',cfg.introduction,'items',result,'campaign',code_used,'revision',cfg.revision);
    ELSIF op='event' AND data->'consent'='true'::jsonb AND code_used IS NOT NULL THEN
        INSERT INTO platform.shop_events(organization_id,campaign,kind,visitor)
        VALUES(org,code_used,data->>'kind',sha256(convert_to(org::text||code_used||(data->>'visitor'),'UTF8')))
        ON CONFLICT DO NOTHING;
        RETURN '{"recorded":true}';
    ELSIF op IS DISTINCT FROM 'order' OR data->'confirmed' IS DISTINCT FROM 'true'::jsonb
        OR jsonb_array_length(data->'lines') NOT BETWEEN 1 AND 50 THEN
        RAISE EXCEPTION 'Invalid operation' USING ERRCODE='22023';
    END IF;
    IF cfg.revision IS DISTINCT FROM (data->>'revision')::int OR cur IS DISTINCT FROM data->>'currency'
       OR (data->>'address'<>'' AND NOT cfg.delivery) THEN
        RAISE EXCEPTION 'Shop changed' USING ERRCODE='23505';
    END IF;
    FOR product IN SELECT value FROM jsonb_array_elements(data->'lines') LOOP
        SELECT * INTO offer FROM platform.shop_offers WHERE organization_id=org AND id=(product->>'id')::uuid;
        qty:=(product->>'quantity')::numeric;
        IF NOT FOUND OR qty<=0 OR qty>offer.available OR offer.price IS DISTINCT FROM (product->>'price')::numeric THEN
            RAISE EXCEPTION 'Offer changed' USING ERRCODE='23505';
        END IF;
        PERFORM commerce_inventory.validate_quantity(org,offer.lot_id,qty);
        amount:=amount+round(offer.price*qty,digits);
        basket:=basket||jsonb_build_array(jsonb_build_object('lot_id',offer.lot_id,'sku',offer.sku,
             'name',offer.name,'unit_price',offer.price::text,'quantity',qty::text));
    END LOOP;
    IF amount<=0 OR amount IS DISTINCT FROM (data->>'total')::numeric THEN
        RAISE EXCEPTION 'Total changed' USING ERRCODE='23505';
    END IF;
    INSERT INTO platform.online_orders(organization_id,warehouse_id,ticket,fingerprint,buyer,phone,address,
        items,total,currency,consent,campaign)
    VALUES(org,cfg.warehouse_id,proof,digest,data->>'buyer',data->>'phone',data->>'address',
        basket,amount,cur,(data->>'consent')::boolean,CASE WHEN (data->>'consent')::boolean THEN code_used END)
    RETURNING * INTO receipt;
    RETURN jsonb_build_object('id',receipt.id,'state',receipt.state,'total',amount::text,'currency',cur,'replayed',false);
END $$;
"""

SQL += r"""
CREATE FUNCTION platform.shop_read(actor uuid,ver uuid,org uuid,request uuid,section text,
    page_start int,selected uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    CASE section
    WHEN 'settings' THEN
        SELECT jsonb_build_object('slug',o.slug,'currency',o.base_currency,'revision',coalesce(s.revision,0),
            'warehouse_id',s.warehouse_id,'introduction',s.introduction,'delivery',s.delivery,'published',s.published)
        INTO result FROM tenancy.organizations o LEFT JOIN platform.stores s ON s.organization_id=o.id WHERE o.id=org;
    WHEN 'campaigns' THEN
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT c.code,c.title,c.active,c.revision,e.views,e.carts,a.orders,a.revenue,a.profit,
                coalesce((SELECT sum(amount) FROM analytics.channel_events
                  WHERE organization_id=org AND campaign=c.code AND channel='web' AND kind='spend'),0)::text AS spend
            FROM platform.campaigns c
            CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE kind='view') AS views,
                count(*) FILTER (WHERE kind='cart') AS carts FROM platform.shop_events
                WHERE organization_id=org AND campaign=c.code) e
            CROSS JOIN LATERAL (SELECT count(*) AS orders,coalesce(sum(p.net_revenue),0)::text AS revenue,
                coalesce(sum(p.net_revenue-p.net_cogs),0)::text AS profit
                FROM platform.online_orders b JOIN commerce_sales.sale_position p ON p.organization_id=org AND p.id=b.sale_id
                WHERE b.organization_id=org AND b.campaign=c.code) a
            WHERE c.organization_id=org ORDER BY c.code LIMIT 51 OFFSET page_start
        ) x;
    WHEN 'orders','provider','unsettled' THEN
        SELECT jsonb_agg(x) INTO result FROM (
            SELECT b.id,b.created_at,b.buyer,b.phone,b.address,b.items,b.total::text,b.currency,b.state,
                b.sale_id,b.bill_number,b.fiscal_reference,b.campaign,
                w.name AS warehouse,p.outstanding_amount::text AS due,p.return_credit::text AS credit,
                CASE WHEN p.id IS NOT NULL THEN 'S-'||lpad(p.receipt_number::text,12,'0') END AS receipt,
                coalesce((SELECT jsonb_agg(jsonb_build_object('method',t.method,'reference',t.external_reference,
                    'amount',t.amount::text,'date',m.settled_on,'net',m.net::text,'fee',m.fee::text) ORDER BY t.id)
                    FROM commerce_sales.payment_entries t LEFT JOIN platform.shop_settlements m
                    ON m.organization_id=org AND m.order_id=b.id AND m.reference=t.external_reference AND m.method=t.method
                    WHERE t.organization_id=org AND t.sale_id=p.id AND t.entry_type='payment'),'[]') AS payments
            FROM platform.online_orders b
            JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=b.warehouse_id
            LEFT JOIN commerce_sales.sale_position p ON p.organization_id=org AND p.id=b.sale_id
            WHERE b.organization_id=org AND (selected IS NULL OR b.id=selected)
              AND (section<>'unsettled' OR EXISTS (
                SELECT FROM commerce_sales.payment_entries t WHERE t.organization_id=org AND t.sale_id=p.id
                  AND t.entry_type='payment' AND t.method IN ('mobile_money','bank_transfer')
                  AND NOT EXISTS (SELECT FROM platform.shop_settlements m WHERE m.organization_id=org
                    AND m.method=t.method AND m.reference=t.external_reference)))
            ORDER BY b.created_at DESC,b.id LIMIT 51 OFFSET page_start
        ) x;
    ELSE RAISE EXCEPTION 'Unknown section' USING ERRCODE='22023';
    END CASE;
    RETURN coalesce(result,'[]');
END $$;

CREATE FUNCTION platform.shop_command(actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb,evidence jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    digest bytea:=sha256(convert_to(jsonb_build_array('shop',op,data)::text,'UTF8'));
    b platform.online_orders%ROWTYPE;
    res jsonb:='{}';
    ref uuid;
    target text;
    code_used text:=data->>'code';
    entry jsonb;
    matches int:=0;
    exceptions jsonb:='[]';
    rev int:=(data->>'revision')::int;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    IF k IS NULL OR data->'confirmed' IS DISTINCT FROM 'true'::jsonb THEN
        RAISE EXCEPTION 'Review required' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF prior.action<>'commercial' OR prior.fingerprint<>digest THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    IF op IN ('bill','collect') AND evidence IS NULL THEN
        SELECT o.* INTO b FROM platform.online_orders o
        JOIN commerce_sales.sale_position p ON p.organization_id=org AND p.id=o.sale_id
        WHERE o.organization_id=org AND o.id=(data->>'order_id')::uuid AND o.currency='TZS'
          AND p.outstanding_amount=o.total AND p.total_paid=0 AND p.return_credit=0
          AND ((op='bill' AND o.bill_number IS NULL) OR (op='collect' AND o.bill_number IS NOT NULL));
        IF NOT FOUND THEN RAISE EXCEPTION 'Order changed' USING ERRCODE='23505'; END IF;
        RETURN jsonb_build_object('amount',b.total::text,'reference',upper(substr(replace(b.id::text,'-',''),1,20)));
    END IF;
    IF op='publish' THEN
        IF tenancy.require_customer_org_role(actor,ver,org,request)<>'owner' THEN
            RAISE EXCEPTION 'Only owners publish' USING ERRCODE='42501';
        END IF;
        IF rev IS DISTINCT FROM coalesce((SELECT revision FROM platform.stores WHERE organization_id=org),0) THEN
            RAISE EXCEPTION 'Changed publication' USING ERRCODE='23505';
        END IF;
        IF (data->>'published')::boolean THEN
            PERFORM commerce_inventory.require_warehouse(org,actor,(data->>'warehouse_id')::uuid);
        END IF;
        INSERT INTO platform.stores(organization_id,warehouse_id,introduction,published,delivery,revision)
        VALUES(org,(data->>'warehouse_id')::uuid,data->>'introduction',(data->>'published')::boolean,
            (data->>'delivery')::boolean,rev+1)
        ON CONFLICT(organization_id) DO UPDATE SET introduction=excluded.introduction,
            published=excluded.published,delivery=excluded.delivery,warehouse_id=excluded.warehouse_id,revision=excluded.revision;
    ELSIF op IN ('campaign','spend') THEN
        IF op='campaign' THEN
            IF rev IS DISTINCT FROM coalesce((SELECT revision FROM platform.campaigns WHERE organization_id=org AND code=code_used),0) THEN
                RAISE EXCEPTION 'Campaign changed' USING ERRCODE='23505';
            END IF;
            INSERT INTO platform.campaigns(organization_id,code,title,active,revision)
            VALUES(org,code_used,data->>'title',(data->>'active')::boolean,rev+1)
            ON CONFLICT(organization_id,code) DO UPDATE SET title=excluded.title,active=excluded.active,revision=excluded.revision;
        ELSE
            IF NOT EXISTS (SELECT FROM platform.campaigns WHERE organization_id=org AND code=code_used) THEN
                RAISE EXCEPTION 'Campaign unavailable' USING ERRCODE='42501';
            END IF;
            PERFORM analytics.record_event(actor,ver,org,request,gen_random_uuid(),jsonb_build_object(
                'kind','spend','campaign',code_used,'amount',data->>'amount','channel','web','consent',true));
        END IF;
    ELSIF op='settlements' THEN
        FOR entry IN SELECT value FROM jsonb_array_elements(data->'entries') LOOP
            SELECT o.id INTO ref FROM platform.online_orders o
            JOIN commerce_sales.payment_entries p ON p.organization_id=org AND p.sale_id=o.sale_id
            WHERE o.organization_id=org AND o.id=(entry->>'order_id')::uuid AND o.currency=entry->>'currency'
                AND (entry->>'settled_on')::date BETWEEN
                    (p.occurred_at AT TIME ZONE (SELECT timezone FROM tenancy.organizations WHERE id=org))::date
                    AND (now() AT TIME ZONE (SELECT timezone FROM tenancy.organizations WHERE id=org))::date
                AND p.entry_type='payment' AND p.method=entry->>'method' AND p.external_reference=entry->>'reference'
                AND p.amount=(entry->>'gross')::numeric AND p.amount=(entry->>'fee')::numeric+(entry->>'net')::numeric;
            IF FOUND THEN
                INSERT INTO platform.shop_settlements VALUES(org,ref,entry->>'method',entry->>'reference',
                    (entry->>'gross')::numeric,(entry->>'fee')::numeric,(entry->>'net')::numeric,
                    (entry->>'settled_on')::date,actor,request) ON CONFLICT DO NOTHING;
                IF FOUND THEN matches:=matches+1;
                ELSE exceptions:=exceptions||jsonb_build_array((matches+jsonb_array_length(exceptions)+1)::text||' already matched'); END IF;
            ELSE exceptions:=exceptions||jsonb_build_array((matches+jsonb_array_length(exceptions)+1)::text||' mismatch'); END IF;
        END LOOP;
        res:=jsonb_build_object('matched',matches,'exceptions',exceptions);
    ELSE
        SELECT * INTO b FROM platform.online_orders
            WHERE organization_id=org AND id=(data->>'order_id')::uuid FOR UPDATE;
        IF NOT FOUND THEN RAISE EXCEPTION 'Order unavailable' USING ERRCODE='42501'; END IF;
        target:=data->>'state';
        IF op='fulfil' AND b.state='requested' AND target='accepted' THEN
            res:=commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'draft.create',
                jsonb_build_object('warehouse_id',b.warehouse_id,'lines',(
                    SELECT jsonb_agg(jsonb_build_object('lot_id',x->>'lot_id','quantity',x->>'quantity') ORDER BY n)
                    FROM jsonb_array_elements(b.items) WITH ORDINALITY t(x,n))),request);
            ref:=(res->>'sale_id')::uuid;
            IF NOT EXISTS (SELECT FROM commerce_sales.sales WHERE organization_id=org AND id=ref
                AND net_amount=b.total AND currency_code=b.currency) OR EXISTS (
                SELECT FROM commerce_sales.sale_lines l WHERE l.organization_id=org AND l.sale_id=ref
                AND l.unit_price IS DISTINCT FROM (b.items->(l.line_number-1)->>'unit_price')::numeric
            ) THEN RAISE EXCEPTION 'Price changed' USING ERRCODE='23505'; END IF;
            PERFORM commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'confirm',jsonb_build_object('sale_id',ref),request);
            res:=commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'complete',
                jsonb_build_object('sale_id',ref,'payments','[]'::jsonb),request);
            IF b.consent THEN
                PERFORM analytics.record_event(actor,ver,org,request,gen_random_uuid(),jsonb_build_object(
                    'kind','attribution','channel','web','campaign',coalesce(b.campaign,''),'sale_id',ref,'consent',true));
            END IF;
            UPDATE platform.online_orders SET sale_id=ref,state=target WHERE id=b.id AND organization_id=org;
            res:=jsonb_build_object('receipt_number',res->>'receipt_number','sale_id',ref);
        ELSIF op='fulfil' AND (
            (b.state='requested' AND target='cancelled') OR
            (b.state='accepted' AND target='ready') OR
            (b.state='ready' AND b.address<>'' AND target='dispatched') OR
            (target='fulfilled' AND (b.state='dispatched' OR (b.state='ready' AND b.address=''))
             AND EXISTS(SELECT FROM commerce_sales.sale_position WHERE organization_id=org AND id=b.sale_id
                        AND outstanding_amount=0 AND refund_due=0 AND net_revenue>0))
        ) THEN
            UPDATE platform.online_orders SET state=target WHERE id=b.id AND organization_id=org;
        ELSIF op='fiscal' AND b.sale_id IS NOT NULL AND b.fiscal_reference IS NULL THEN
            UPDATE platform.online_orders SET fiscal_reference=data->>'reference' WHERE id=b.id AND organization_id=org;
        ELSIF op IN ('bill','collect') AND b.currency='TZS' AND b.sale_id IS NOT NULL
          AND evidence->>'reference'=upper(substr(replace(b.id::text,'-',''),1,20))
          AND EXISTS (SELECT FROM commerce_sales.sale_position WHERE organization_id=org AND id=b.sale_id
                     AND outstanding_amount=b.total AND return_credit=0 AND total_paid=0) THEN
            IF op='bill' AND b.bill_number IS NULL THEN
                UPDATE platform.online_orders SET bill_number=evidence->>'reference' WHERE organization_id=org AND id=b.id;
            ELSIF op='collect' AND b.bill_number=evidence->>'reference'
              AND evidence->>'currency'=b.currency AND (evidence->>'amount')::numeric=b.total
              AND evidence->>'status'='SUCCESS' AND evidence->>'payment'=data->>'payment' THEN
                PERFORM commerce_sales.customer_command(actor,ver,org,gen_random_uuid(),'payment.record',
                    jsonb_build_object('sale_id',b.sale_id,'method',data->>'method','amount',b.total::text,
                                       'external_reference',evidence->>'payment'),request);
            ELSE RAISE EXCEPTION 'Payment mismatch' USING ERRCODE='23505'; END IF;
        ELSE RAISE EXCEPTION 'Order changed' USING ERRCODE='23505'; END IF;
        INSERT INTO platform.shop_history VALUES(org,b.id,actor,request,coalesce(target,op),clock_timestamp());
        res:=res||jsonb_build_object('order_id',b.id,'state',target);
    END IF;
    res:=jsonb_strip_nulls(res||jsonb_build_object('action','shop_'||op,'committed',true,'replayed',false));
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',digest,res);
    RETURN res;
END $$;

REVOKE ALL ON FUNCTION platform.shop_public(text,text,jsonb),
    platform.shop_read(uuid,uuid,uuid,uuid,text,int,uuid),
    platform.shop_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.shop_public(text,text,jsonb),
    platform.shop_read(uuid,uuid,uuid,uuid,text,int,uuid),
    platform.shop_command(uuid,uuid,uuid,uuid,uuid,text,jsonb,jsonb) TO perodeai_app;
"""


# Preserve analytics permissions and bounds. Aggregate consented web visits
# in the same snapshot as sales without manufacturing a staff actor.
SQL += r"""
CREATE OR REPLACE FUNCTION analytics.features(
    actor uuid, session_version uuid, org uuid, request uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb; zone text; today date; currency_code text;
BEGIN
    PERFORM analytics.authorize(actor,session_version,org,request,'insights.read');
    SELECT timezone,base_currency INTO zone,currency_code FROM tenancy.organizations WHERE id=org;
    today := (now() AT TIME ZONE zone)::date;
    -- Do not leak late returns into a historical forecast. Use original
    -- checkout amounts for backtests and current net amounts for RFM and ROI.
    WITH sales AS MATERIALIZED (
        SELECT s.id,s.customer_id,(s.completed_at AT TIME ZONE zone)::date AS day,
            s.net_amount,s.net_revenue,s.original_cogs,s.net_cogs,
            coalesce(e.channel,'unattributed') AS channel,coalesce(e.campaign,'') AS campaign
        FROM commerce_sales.sale_position s
        LEFT JOIN analytics.channel_events e ON e.organization_id=s.organization_id AND e.sale_id=s.id
        WHERE s.organization_id=org AND s.status='completed'
    ), units AS (
        SELECT s.id,sum(l.quantity) AS quantity
        FROM sales s JOIN commerce_sales.sale_lines l ON l.organization_id=org AND l.sale_id=s.id
        WHERE s.day >= today-371 AND s.day < today GROUP BY s.id
    ), daily AS (
        SELECT s.day,sum(u.quantity)::text AS units,sum(s.net_amount)::text AS revenue,
               sum(s.original_cogs)::text AS cost
        FROM sales s JOIN units u USING(id) GROUP BY s.day
        UNION ALL SELECT today-1,'0','0','0'
            WHERE EXISTS (SELECT FROM units)
              AND NOT EXISTS (SELECT FROM sales WHERE day=today-1)
    ), rfm AS (
        SELECT c.id,today-max(s.day) AS recency_days,count(s.id) AS frequency,
               coalesce(sum(s.net_revenue),0)::text AS monetary
        FROM commerce_crm.customers c LEFT JOIN sales s ON s.customer_id=c.id
        WHERE c.organization_id=org GROUP BY c.id
        ORDER BY max(s.day) DESC NULLS LAST,c.id LIMIT 501
    ), recent AS (
        SELECT l.variant_id,sum(l.quantity) AS units
        FROM commerce_sales.sale_lines l JOIN sales s ON l.sale_id=s.id
        WHERE l.organization_id=org AND s.day >= today-30 AND s.day < today GROUP BY l.variant_id
    ), stock AS (
        SELECT p.variant_id,p.product,p.variant,p.unit_code,p.available::text,
               coalesce(r.units,0)::text AS units_30d,p.price::text,p.unit_cost::text
        FROM analytics.current_products p LEFT JOIN recent r USING(variant_id)
        WHERE p.organization_id=org ORDER BY r.units DESC NULLS LAST,p.variant_id LIMIT 501
    ), activity AS (
        SELECT channel,campaign,count(*) FILTER(WHERE kind='view') AS views,
            count(*) FILTER(WHERE kind='cart') AS carts,sum(amount) AS spend
        FROM (
            SELECT channel,campaign,kind,amount FROM analytics.channel_events WHERE organization_id=org
            UNION ALL
            SELECT 'web',campaign,kind,NULL::numeric FROM platform.shop_events WHERE organization_id=org
        ) visits GROUP BY channel,campaign
    ), attributed AS (
        SELECT channel,campaign,count(*) AS orders,sum(net_revenue) AS revenue,sum(net_cogs) AS cost
        FROM sales GROUP BY channel,campaign
    ), channels AS (
        SELECT channel,campaign,coalesce(views,0) AS views,coalesce(carts,0) AS carts,
            coalesce(orders,0) AS orders,coalesce(revenue,0)::text AS revenue,
            coalesce(cost,0)::text AS cost,spend::text
        FROM activity FULL JOIN attributed USING(channel,campaign)
        ORDER BY channel,campaign LIMIT 501
    )
    SELECT jsonb_build_object(
        'currency',currency_code,'date',today,
        'today',(SELECT jsonb_build_object('orders',count(*),'revenue',coalesce(sum(net_revenue),0)::text,
                     'gross_profit',coalesce(sum(net_revenue-net_cogs),0)::text)
                 FROM sales WHERE day=today),
        'days',coalesce((SELECT jsonb_agg(d ORDER BY day) FROM daily d),'[]'),
        'customers',coalesce((SELECT jsonb_agg(r) FROM rfm r),'[]'),
        'stock',coalesce((SELECT jsonb_agg(st) FROM stock st),'[]'),
        'channels',coalesce((SELECT jsonb_agg(ch) FROM channels ch),'[]'),
        'sentiment',(SELECT jsonb_build_object(
            'positive',count(*) FILTER(WHERE sentiment='positive'),
            'negative',count(*) FILTER(WHERE sentiment='negative'),
            'uncertain',count(*) FILTER(WHERE sentiment='uncertain'))
            FROM analytics.channel_events WHERE organization_id=org AND kind='review')
    ) INTO result;
    RETURN result;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0004_operations")]
    operations = [migrations.RunSQL(sql=SQL)]
