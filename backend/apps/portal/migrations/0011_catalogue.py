from django.db import migrations

SQL = r"""
-- Cost is deliberately absent from the general-purpose variant and checkout lists.
CREATE FUNCTION platform.catalogue_review(
    actor uuid,ver uuid,org uuid,request uuid,term text,start_at integer
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    PERFORM commerce_catalog.require_permission(actor,ver,org,'catalog.cost.read',request);
    IF start_at IS NULL OR start_at NOT BETWEEN 0 AND 100000
        OR term IS NULL OR length(term)>128 THEN
        RAISE EXCEPTION 'Invalid catalogue filters' USING ERRCODE='22023';
    END IF;
    SELECT jsonb_agg(x ORDER BY x.sku,x.id) INTO result FROM (
        SELECT v.id,v.sku,v.unit_code,p.name,v.name AS variant,
               p.version::text AS product_version,v.version::text AS variant_version,
               pr.revision::text AS revision,pr.selling_price::text,pr.acquisition_cost::text
        FROM commerce_catalog.product_variants v
        JOIN commerce_catalog.products p ON p.organization_id=org AND p.id=v.product_id
        JOIN LATERAL (
            SELECT revision,selling_price,acquisition_cost FROM commerce_catalog.variant_prices
            WHERE organization_id=org AND variant_id=v.id ORDER BY revision DESC LIMIT 1
        ) pr ON true
        WHERE v.organization_id=org AND p.status='active' AND v.status='active'
          AND strpos(lower(concat_ws(' ',p.name,v.name,v.sku)),lower(term))>0
        ORDER BY v.sku,v.id LIMIT 51 OFFSET start_at
    ) x;
    RETURN coalesce(result,'[]'::jsonb);
END $$;

CREATE FUNCTION platform.catalogue_edit(
    actor uuid,ver uuid,org uuid,request uuid,k uuid,op text,data jsonb
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
    prior platform.retail_commands%ROWTYPE;
    fingerprint_value bytea := sha256(convert_to(jsonb_build_array(op,data)::text,'UTF8'));
    v commerce_catalog.product_variants%ROWTYPE;
    p commerce_catalog.products%ROWTYPE;
    pr commerce_catalog.variant_prices%ROWTYPE;
    result jsonb;
BEGIN
    PERFORM platform.retail_authorize(actor,ver,org,request);
    PERFORM commerce_catalog.require_permission(actor,ver,org,'catalog.cost.read',request);
    IF k IS NULL OR op IS DISTINCT FROM 'catalogue_edit'
        OR data->'confirmed' IS DISTINCT FROM 'true'::jsonb
        OR nullif(btrim(data->>'reason'),'') IS NULL
        OR nullif(btrim(data->>'name'),'') IS NULL
        OR nullif(btrim(data->>'variant'),'') IS NULL
        OR coalesce((data->>'selling_price')::numeric,0)<=0 OR NOT (data ? 'acquisition_cost') THEN
        RAISE EXCEPTION 'Incomplete catalogue review' USING ERRCODE='22023';
    END IF;
    SELECT * INTO prior FROM platform.retail_commands
        WHERE organization_id=org AND actor_id=actor AND command_key=k;
    IF FOUND THEN
        IF prior.action<>'commercial' OR prior.fingerprint<>fingerprint_value THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE='23505';
        END IF;
        RETURN prior.result || '{"replayed":true}'::jsonb;
    END IF;
    SELECT * INTO v FROM commerce_catalog.product_variants
        WHERE organization_id=org AND id=(data->>'variant_id')::uuid AND status='active' FOR UPDATE;
    SELECT * INTO p FROM commerce_catalog.products
        WHERE organization_id=org AND id=v.product_id AND status='active' FOR UPDATE;
    SELECT * INTO pr FROM commerce_catalog.variant_prices
        WHERE organization_id=org AND variant_id=v.id ORDER BY revision DESC LIMIT 1;
    IF p.id IS NULL OR pr.id IS NULL
        OR v.version IS DISTINCT FROM (data->>'variant_version')::bigint
        OR p.version IS DISTINCT FROM (data->>'product_version')::bigint
        OR pr.revision IS DISTINCT FROM (data->>'expected_revision')::bigint THEN
        RAISE EXCEPTION 'Review current catalogue details' USING ERRCODE='23505';
    END IF;
    IF p.name<>data->>'name' THEN
        PERFORM commerce_catalog.customer_write(actor,ver,org,'product.update',p.id,
            jsonb_build_object('expected_version',p.version,'name',data->>'name',
                'brand',p.brand,'description',p.description,'category_id',p.category_id),request);
    END IF;
    IF v.name<>data->>'variant' THEN
        PERFORM commerce_catalog.customer_write(actor,ver,org,'variant.update',v.id,
            jsonb_build_object('expected_version',v.version,'name',data->>'variant'),request);
    END IF;
    IF pr.selling_price IS DISTINCT FROM (data->>'selling_price')::numeric
        OR pr.acquisition_cost IS DISTINCT FROM (data->>'acquisition_cost')::numeric THEN
        result := commerce_catalog.customer_write(actor,ver,org,'price.create',v.id,data,request);
        pr.revision := (result->>'revision')::bigint;
    ELSIF p.name=data->>'name' AND v.name=data->>'variant' THEN
        RAISE EXCEPTION 'No change' USING ERRCODE='22023';
    END IF;
    result := jsonb_build_object('action',op,'committed',true,'replayed',false,
        'product_id',p.id,'variant_id',v.id,'sku',v.sku,'revision',pr.revision);
    INSERT INTO platform.retail_commands(organization_id,actor_id,command_key,request_id,action,fingerprint,result)
        VALUES(org,actor,k,request,'commercial',fingerprint_value,result);
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION platform.catalogue_review(uuid,uuid,uuid,uuid,text,integer),
    platform.catalogue_edit(uuid,uuid,uuid,uuid,uuid,text,jsonb)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.catalogue_review(uuid,uuid,uuid,uuid,text,integer),
    platform.catalogue_edit(uuid,uuid,uuid,uuid,uuid,text,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0010_stock_history")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION platform.catalogue_review(uuid,uuid,uuid,uuid,text,integer),
                    platform.catalogue_edit(uuid,uuid,uuid,uuid,uuid,text,jsonb)
            """,
        )
    ]
