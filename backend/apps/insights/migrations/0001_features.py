from django.db import migrations

SQL = r"""
GRANT USAGE ON SCHEMA analytics TO perodeai_app;
INSERT INTO tenancy.role_permissions(role_code,permission_code) VALUES
    ('owner','insights.read'), ('admin','insights.read'),
    ('owner','insights.record'), ('admin','insights.record');

-- No browsing identity, IP, free-form review or conversation is retained.
CREATE TABLE analytics.channel_events (
    organization_id uuid NOT NULL REFERENCES tenancy.organizations,
    id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    consent boolean NOT NULL CHECK (consent),
    channel text NOT NULL CHECK (channel IN ('web','store','whatsapp','social','marketplace')),
    campaign text NOT NULL DEFAULT '' CHECK (campaign ~ '^[A-Z0-9_-]{0,32}$'),
    kind text NOT NULL CHECK (kind IN ('view','cart','spend','attribution','review')),
    sale_id uuid,
    amount numeric CHECK (amount > 0 AND amount < 1e20 AND round(amount,2)=amount),
    sentiment text CHECK (sentiment IN ('positive','negative','uncertain')),
    fingerprint bytea NOT NULL CHECK (octet_length(fingerprint)=32),
    PRIMARY KEY (organization_id,id),
    UNIQUE (organization_id,sale_id),
    FOREIGN KEY (organization_id,sale_id) REFERENCES commerce_sales.sales(organization_id,id),
    CHECK ((kind='attribution')=(sale_id IS NOT NULL)),
    CHECK ((kind='spend')=(amount IS NOT NULL)),
    CHECK ((kind='review')=(sentiment IS NOT NULL))
);
CREATE INDEX channel_metrics ON analytics.channel_events (organization_id,channel,campaign);
ALTER TABLE analytics.channel_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE analytics.channel_events FORCE ROW LEVEL SECURITY;
CREATE POLICY metrics_owner ON analytics.channel_events TO perodeai_owner USING(true) WITH CHECK(true);

CREATE FUNCTION analytics.authorize(
    actor uuid, session_version uuid, org uuid, request uuid, permission text
) RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog,pg_temp AS $$
DECLARE role_name text;
BEGIN
    role_name := tenancy.require_customer_org_role(actor,session_version,org,request);
    IF NOT EXISTS (SELECT FROM tenancy.role_permissions
                   WHERE role_code=role_name AND permission_code=permission) THEN
        RAISE EXCEPTION 'Insights access denied' USING ERRCODE='42501';
    END IF;
END $$;

CREATE FUNCTION analytics.record_event(
    actor uuid, session_version uuid, org uuid, request uuid, k uuid, data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior analytics.channel_events%ROWTYPE;
    sale uuid := (data->>'sale_id')::uuid;
    digest bytea := sha256(convert_to(data::text,'UTF8'));
BEGIN
    PERFORM analytics.authorize(actor,session_version,org,request,'insights.record');
    SELECT * INTO prior FROM analytics.channel_events WHERE organization_id=org AND id=k;
    IF FOUND THEN
        IF prior.fingerprint <> digest OR prior.actor_id <> actor THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN jsonb_build_object('id',k,'replayed',true);
    END IF;
    IF sale IS NOT NULL AND NOT EXISTS (
        SELECT FROM commerce_sales.sales WHERE organization_id=org AND id=sale AND status='completed'
    ) THEN
        RAISE EXCEPTION 'Unavailable sale' USING ERRCODE='22023';
    END IF;
    INSERT INTO analytics.channel_events
        (organization_id,id,actor_id,request_id,consent,channel,campaign,kind,
         sale_id,amount,sentiment,fingerprint)
    VALUES (org,k,actor,request,(data->>'consent')::boolean,data->>'channel',
        coalesce(data->>'campaign',''),data->>'kind',sale,(data->>'amount')::numeric,
        data->>'sentiment',digest);
    RETURN jsonb_build_object('id',k,'replayed',false);
END $$;

-- Aggregate only inventory that can be offered. Exclude reservations,
-- closed sites and expired lots. Do not fall back to an old price revision.
CREATE VIEW analytics.current_products WITH (security_invoker=true) AS
SELECT v.organization_id,v.id AS variant_id,p.name AS product,v.name AS variant,
       v.sku,v.unit_code,price.selling_price AS price,o.base_currency AS currency,
       coalesce(stock.available,0) AS available,stock.unit_cost
FROM commerce_catalog.product_variants v
JOIN commerce_catalog.products p ON p.organization_id=v.organization_id AND p.id=v.product_id
JOIN tenancy.organizations o ON o.id=v.organization_id
LEFT JOIN LATERAL (
    SELECT currency_code,selling_price FROM commerce_catalog.variant_prices
    WHERE organization_id=v.organization_id AND variant_id=v.id
    ORDER BY revision DESC LIMIT 1
) price ON price.currency_code=o.base_currency
LEFT JOIN LATERAL (
    SELECT sum(b.on_hand-b.reserved) AS available,
           round(sum(b.inventory_value)/nullif(sum(b.on_hand),0),6) AS unit_cost
    FROM commerce_inventory.inventory_items i
    JOIN commerce_inventory.inventory_lots l ON l.organization_id=i.organization_id AND l.item_id=i.id
    JOIN commerce_inventory.stock_balances b ON b.organization_id=l.organization_id AND b.lot_id=l.id
    JOIN commerce_inventory.warehouses w ON w.organization_id=b.organization_id AND w.id=b.warehouse_id
    JOIN tenancy.branches br ON br.organization_id=w.organization_id AND br.id=w.branch_id
    WHERE i.organization_id=v.organization_id AND i.variant_id=v.id AND w.is_active
      AND br.status='active' AND (l.expires_on IS NULL OR l.expires_on > (now() AT TIME ZONE o.timezone)::date)
) stock ON true
WHERE v.status='active' AND p.status='active';

CREATE FUNCTION analytics.find_products(
    actor uuid, session_version uuid, org uuid, request uuid, query text
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,session_version,org,request,'insights.read');
    IF query IS NULL OR length(btrim(query)) NOT BETWEEN 2 AND 100 THEN
        RAISE EXCEPTION 'Invalid product query' USING ERRCODE='22023';
    END IF;
    SELECT jsonb_agg(matches) INTO result FROM (
        SELECT variant_id,product,variant,sku,unit_code,price::text,currency,available::text
        FROM analytics.current_products
        WHERE organization_id=org AND price IS NOT NULL
          AND strpos(lower(product || ' ' || variant || ' ' || sku),lower(btrim(query))) > 0
        ORDER BY (lower(sku)=lower(query)) DESC, (available>0) DESC, product,variant_id LIMIT 5
    ) matches;
    RETURN coalesce(result,'[]'::jsonb);
END $$;

CREATE FUNCTION analytics.features(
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
        FROM analytics.channel_events WHERE organization_id=org GROUP BY channel,campaign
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

REVOKE ALL ON analytics.channel_events,analytics.current_products
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
REVOKE ALL ON FUNCTION analytics.authorize(uuid,uuid,uuid,uuid,text),
    analytics.record_event(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.find_products(uuid,uuid,uuid,uuid,text),
    analytics.features(uuid,uuid,uuid,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.record_event(uuid,uuid,uuid,uuid,uuid,jsonb),
    analytics.find_products(uuid,uuid,uuid,uuid,text),
    analytics.features(uuid,uuid,uuid,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("accounting", "0002_commercial_posting")]
    operations = [migrations.RunSQL(sql=SQL)]
