from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("accounting", "0002_commercial_posting")]

    operations = [
        # At deferred trigger time the command's SECURITY DEFINER frame has
        # exited. Keep the fixed search_path and private EXECUTE ACL from 0001.
        migrations.RunSQL(
            "ALTER FUNCTION commerce_finance.check_journal() SECURITY DEFINER"
        ),
    ]
