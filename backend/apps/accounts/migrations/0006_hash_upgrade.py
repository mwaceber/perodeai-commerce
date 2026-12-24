from django.db import migrations

SQL = r"""
-- Change only the representation after successful password verification.
-- Do not consume reset tokens or overwrite a concurrent password or factor change.
CREATE FUNCTION identity.upgrade_password_hash(
    actor uuid,ver uuid,previous text,replacement text
) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
    IF replacement IS NULL OR replacement NOT LIKE 'argon2$argon2id$%' THEN
        RAISE EXCEPTION 'Unsupported password hash' USING ERRCODE='22023';
    END IF;
    UPDATE identity.auth_users u SET password=replacement,updated_at=now()
    WHERE u.principal_id=actor AND u.session_version=ver AND u.password=previous
        AND u.is_active AND u.email_verified_at IS NOT NULL
        AND EXISTS(SELECT FROM identity.principals p WHERE p.id=actor AND p.status='active');
    RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION identity.upgrade_password_hash(uuid,uuid,text,text)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION identity.upgrade_password_hash(uuid,uuid,text,text) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("accounts", "0005_authenticator")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION identity.upgrade_password_hash(uuid,uuid,text,text)",
        )
    ]
