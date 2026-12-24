from django.db import migrations

SQL = r"""
-- The internal series builder takes an exclusive local cutoff. Callers of the
-- public function cannot advance it past the beginning of the current day.
CREATE FUNCTION analytics.sku_days(org uuid,variant uuid,branch uuid,zone text,cutoff date)
RETURNS jsonb LANGUAGE sql STABLE SET search_path=pg_catalog,pg_temp AS $$
    WITH raw AS MATERIALIZED (
        SELECT m.operation_id,m.occurred_at,l.id AS lot,l.expires_on,
               m.quantity_delta-m.reserved_delta AS change
        FROM commerce_inventory.inventory_items i
        JOIN commerce_inventory.inventory_lots l ON l.organization_id=org AND l.item_id=i.id
        JOIN commerce_inventory.stock_movements m ON m.organization_id=org AND m.lot_id=l.id
        JOIN commerce_inventory.warehouses w ON w.organization_id=org AND w.id=m.warehouse_id
        WHERE i.organization_id=org AND i.variant_id=variant AND (branch IS NULL OR w.branch_id=branch)
          AND m.occurred_at < (cutoff::timestamp AT TIME ZONE zone)
          AND (l.expires_on IS NULL OR m.occurred_at < ((l.expires_on+1)::timestamp AT TIME ZONE zone))
    ), changes AS (
        -- Combine transfer legs before finding intraday lows. A transfer within
        -- this scope never creates a fictitious instant of zero availability.
        SELECT min(occurred_at) AS instant,operation_id AS source,sum(change) AS change
        FROM raw GROUP BY operation_id
        UNION ALL
        SELECT (expires_on+1)::timestamp AT TIME ZONE zone,lot,-sum(change)
        FROM raw WHERE expires_on<cutoff GROUP BY lot,expires_on
    ), movements AS (
        SELECT (instant AT TIME ZONE zone)::date AS day,change,
               sum(change) OVER (ORDER BY instant,source ROWS UNBOUNDED PRECEDING) AS available
        FROM changes
    ), balances AS (
        SELECT greatest(day,cutoff-365) AS day,sum(change) AS delta,min(available) AS low
        FROM movements WHERE day<cutoff GROUP BY 1
    ), sales AS (
        SELECT (s.completed_at AT TIME ZONE zone)::date AS day,sum(l.quantity) AS units,sum(l.net_amount) AS revenue
        FROM commerce_sales.sales s JOIN commerce_sales.sale_lines l ON l.organization_id=org AND l.sale_id=s.id
        WHERE s.organization_id=org AND s.status='completed' AND l.variant_id=variant
          AND (branch IS NULL OR s.branch_id=branch)
          AND s.completed_at>=((cutoff-364)::timestamp AT TIME ZONE zone)
          AND s.completed_at<(cutoff::timestamp AT TIME ZONE zone)
        GROUP BY 1
    ), calendar AS (
        SELECT d.day,b.low,
            sum(b.delta) OVER (ORDER BY d.day ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS opening
        FROM (SELECT cutoff-n AS day FROM generate_series(1,365) n) d
        LEFT JOIN balances b USING(day)
    )
    SELECT jsonb_agg(jsonb_build_object('day',c.day,'units',coalesce(s.units,0)::text,
        'revenue',coalesce(s.revenue,0)::text,
        'availability',CASE WHEN c.opening IS NULL THEN 'unknown'
                            WHEN c.opening<=0 OR c.low<=0 THEN 'stockout'
                            ELSE 'available' END) ORDER BY c.day)
    FROM calendar c LEFT JOIN sales s USING(day) WHERE c.day>=cutoff-364
$$;

CREATE FUNCTION analytics.sku_history(
    actor uuid,ver uuid,org uuid,request uuid,sku_code text,variant uuid,branch uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE item record; zone text; currency text; today date;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org AND principal_id=actor
        AND status='active' AND branch_scope='all') OR (branch IS NOT NULL AND NOT EXISTS (
            SELECT FROM tenancy.branches WHERE organization_id=org AND id=branch
        )) THEN RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501'; END IF;
    IF (sku_code IS NULL)=(variant IS NULL) THEN
        RAISE EXCEPTION 'Select one item' USING ERRCODE='22023';
    END IF;
    SELECT v.id,v.sku,v.unit_code,p.name AS product,v.name AS label INTO item
    FROM commerce_catalog.product_variants v
    JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
    WHERE v.organization_id=org AND v.status='active' AND p.status='active' AND p.product_type='physical'
      AND (v.id=variant OR v.sku=upper(sku_code));
    IF NOT FOUND THEN RETURN '{}'::jsonb; END IF;
    SELECT timezone,base_currency INTO zone,currency FROM tenancy.organizations WHERE id=org;
    today := (statement_timestamp() AT TIME ZONE zone)::date;
    RETURN jsonb_build_object('sku',item.sku,'product',item.product,'variant',item.label,
        'unit',item.unit_code,'date',today,'timezone',zone,'currency',currency,'branch',branch,
        'history',analytics.sku_days(org,item.id,branch,zone,today));
END $$;
REVOKE ALL ON FUNCTION analytics.sku_days(uuid,uuid,uuid,text,date),
    analytics.sku_history(uuid,uuid,uuid,uuid,text,uuid,uuid)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION analytics.sku_history(uuid,uuid,uuid,uuid,text,uuid,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0004_day_review")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION analytics.sku_history(uuid,uuid,uuid,uuid,text,uuid,uuid),
                    analytics.sku_days(uuid,uuid,uuid,text,date)
            """,
        )
    ]
