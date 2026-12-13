from django.core.management.base import (
    BaseCommand,
    CommandError,
)
from django.db import connection

from apps.accounts.repository import execute


class Command(BaseCommand):
    help = "Remove expired authentication state."

    def handle(self, *args, **options):
        if connection.settings_dict["USER"] != "perodeai_tenant_operator":
            raise CommandError("Operator settings are required.")

        execute("SELECT identity.cleanup_auth_state()")

        self.stdout.write(self.style.SUCCESS("Expired authentication state removed."))
