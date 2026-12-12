from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
                GRANT SELECT
                ON TABLE platform.django_migrations
                TO perodeai_app;
            """,
            reverse_sql="""
                REVOKE SELECT
                ON TABLE platform.django_migrations
                FROM perodeai_app;
            """,
        ),
    ]
