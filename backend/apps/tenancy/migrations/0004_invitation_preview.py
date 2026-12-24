from django.db import migrations

SQL = r"""
-- No mutation. Acceptance revalidates the token, inviter and branch grants
-- under lock even if the UI has already presented this preview.
CREATE FUNCTION tenancy.invitation_preview(actor uuid,ver uuid,digest text,request uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE recipient text; item record;
BEGIN
    recipient := tenancy.require_customer_actor(actor,ver,request);
    SELECT i.organization_id,i.role_code,i.branch_scope,i.branch_ids,o.display_name,o.slug
    INTO item FROM tenancy.employee_invitations i
    JOIN tenancy.organizations o ON o.id=i.organization_id AND o.status='active'
    JOIN tenancy.memberships m ON m.organization_id=o.id AND m.principal_id=i.invited_by
    JOIN identity.auth_users u ON u.principal_id=m.principal_id
    JOIN identity.principals p ON p.id=m.principal_id
    WHERE i.token_digest=digest AND i.status='pending' AND i.expires_at>clock_timestamp()
        AND i.email=recipient AND m.status='active' AND u.is_active
        AND u.email_verified_at IS NOT NULL AND p.status='active'
        AND tenancy.can_manage_role(m.role_code,i.role_code);
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invitation unavailable' USING ERRCODE='22023';
    END IF;
    PERFORM tenancy.validate_branch_scope(item.organization_id,item.role_code,
        item.branch_scope,item.branch_ids);
    RETURN jsonb_build_object('business',item.display_name,'slug',item.slug,
        'role',item.role_code,'branch_scope',item.branch_scope,'branches',
        coalesce((SELECT jsonb_agg(name ORDER BY name,id) FROM tenancy.branches
            WHERE organization_id=item.organization_id AND id=ANY(item.branch_ids)),'[]'::jsonb));
END $$;
REVOKE ALL ON FUNCTION tenancy.invitation_preview(uuid,uuid,text,uuid)
    FROM PUBLIC,perodeai_worker,perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION tenancy.invitation_preview(uuid,uuid,text,uuid) TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0003_membership_scope")]
    operations = [
        migrations.RunSQL(
            SQL,
            reverse_sql="DROP FUNCTION tenancy.invitation_preview(uuid,uuid,text,uuid)",
        )
    ]
