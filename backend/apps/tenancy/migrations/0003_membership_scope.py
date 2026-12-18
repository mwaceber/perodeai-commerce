from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0002_business_management")]

    operations = [
        # Enforce new writes without scanning or changing existing memberships.
        migrations.RunSQL(
            """
            ALTER TABLE tenancy.memberships
            ADD CONSTRAINT memberships_branch_scope_values
            CHECK (branch_scope IN ('all', 'assigned')) NOT VALID
            """
        ),
    ]
