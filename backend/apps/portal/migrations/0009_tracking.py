from django.db import migrations

SQL = r"""
-- Preserve the original ticket and replay checks. Never accept an order ID
-- supplied by the visitor when looking up the terminal payment state.
ALTER FUNCTION platform.shop_public(text,text,jsonb) RENAME TO shop_public_base;
REVOKE EXECUTE ON FUNCTION platform.shop_public_base(text,text,jsonb) FROM perodeai_app;
CREATE FUNCTION platform.shop_public(shop text,op text,data jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE result jsonb;
BEGIN
    result := platform.shop_public_base(shop,op,data);
    IF op IN ('track','order') AND result->>'id' IS NOT NULL AND EXISTS (
        SELECT FROM platform.online_orders b
        JOIN tenancy.organizations o ON o.id=b.organization_id
        WHERE o.slug=shop AND b.id=(result->>'id')::uuid
          AND platform.bill_state(b.organization_id,b.id) IN ('REVERSED','REFUNDED','credited')
    ) THEN
        result := result || '{"payment_returned":true,"bill_number":null,"due":null}'::jsonb;
    END IF;
    RETURN result;
END $$;
REVOKE ALL ON FUNCTION platform.shop_public(text,text,jsonb)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION platform.shop_public(text,text,jsonb) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("portal", "0008_counter")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="""
                DROP FUNCTION platform.shop_public(text,text,jsonb);
                ALTER FUNCTION platform.shop_public_base(text,text,jsonb) RENAME TO shop_public;
                GRANT EXECUTE ON FUNCTION platform.shop_public(text,text,jsonb) TO perodeai_app;
            """,
        )
    ]
