from django.db import migrations

SQL = r"""
-- Preserve the public store's availability, publication and campaign checks.
-- Apply the price bound before pagination and only in the store's currency.
CREATE FUNCTION platform.catalog_below(shop text,data jsonb,ceiling_price numeric,iso text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE base jsonb; offers jsonb;
BEGIN
    base := platform.shop_public(shop,'catalog',data);
    IF iso<>'' AND iso<>base->>'currency' THEN
        RETURN base || '{"items":[],"currency_mismatch":true}'::jsonb;
    END IF;
    SELECT coalesce(jsonb_agg(x ORDER BY x.name,x.sku),'[]') INTO offers FROM (
        SELECT v.id,v.sku,v.name,v.variant,v.unit_code,v.price::text
        FROM platform.shop_offers v
        JOIN tenancy.organizations o ON o.id=v.organization_id
        WHERE o.slug=shop AND o.base_currency=base->>'currency'
            AND v.price<ceiling_price
            AND strpos(lower(concat_ws(' ',v.sku,v.name,v.variant)),lower(data->>'search'))>0
        ORDER BY v.name,v.sku LIMIT 25 OFFSET (data->>'offset')::integer
    ) x;
    RETURN jsonb_set(base,'{items}',offers);
END $$;

CREATE FUNCTION analytics.products_below(actor uuid,ver uuid,org uuid,request uuid,term text,ceiling_price numeric,iso text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM analytics.authorize(actor,ver,org,request,'insights.read');
    IF NOT EXISTS (SELECT FROM tenancy.memberships WHERE organization_id=org AND principal_id=actor
                    AND status='active' AND branch_scope='all') THEN
        RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501';
    END IF;
    SELECT coalesce(jsonb_agg(x),'[]') INTO result FROM (
        SELECT variant_id,product,variant,sku,unit_code,price::text,currency,available::text
        FROM analytics.current_products
        WHERE organization_id=org AND price>0 AND price<ceiling_price AND available>0
            AND (iso='' OR currency=iso)
            AND strpos(lower(concat_ws(' ',product,variant,sku)),lower(term))>0
        ORDER BY (lower(sku)=lower(term)) DESC,product,variant_id LIMIT 5
    ) x;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION platform.catalog_below(text,jsonb,numeric,text),
    analytics.products_below(uuid,uuid,uuid,uuid,text,numeric,text)
    FROM PUBLIC,perodeai_app,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.catalog_below(text,jsonb,numeric,text),
    analytics.products_below(uuid,uuid,uuid,uuid,text,numeric,text) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("insights", "0007_journey_review")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
            DROP FUNCTION platform.catalog_below(text,jsonb,numeric,text),
                analytics.products_below(uuid,uuid,uuid,uuid,text,numeric,text)
        """,
        )
    ]
