from uuid import UUID

from django.core.management.base import (
    BaseCommand,
    CommandError,
)
from django.db import connection

from apps.accounts.repository import (
    set_account_enabled,
)


class Command(BaseCommand):
    help = "Enable or disable an activated account."

    def add_arguments(self, parser):
        parser.add_argument(
            "principal_id",
            type=UUID,
        )

        parser.add_argument(
            "status",
            choices=["enabled", "disabled"],
        )

    def handle(self, *args, **options):
        if connection.settings_dict["USER"] != "perodeai_tenant_operator":
            raise CommandError("Operator settings are required.")

        changed = set_account_enabled(
            options["principal_id"],
            options["status"] == "enabled",
        )

        if not changed:
            raise CommandError("No eligible account state change.")

        self.stdout.write(self.style.SUCCESS("Account status updated."))
