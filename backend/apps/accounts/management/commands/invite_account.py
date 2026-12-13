from uuid import UUID

from django.core.exceptions import ValidationError
from django.core.management.base import (
    BaseCommand,
    CommandError,
)
from django.core.validators import validate_email
from django.db import connection

from apps.accounts.security import normalize_email
from apps.accounts.services import invite_account


class Command(BaseCommand):
    help = "Invite a PerodeAI authentication account."

    def add_arguments(self, parser):
        parser.add_argument("email")

        parser.add_argument(
            "--principal-id",
            type=UUID,
            default=None,
        )

    def handle(self, *args, **options):
        if connection.settings_dict["USER"] != "perodeai_tenant_operator":
            raise CommandError("Operator settings are required.")

        email = normalize_email(options["email"])

        try:
            validate_email(email)

        except ValidationError as exc:
            raise CommandError("Invalid email address.") from exc

        try:
            principal_id = invite_account(
                email=email,
                principal_id=options["principal_id"],
            )

        except Exception as exc:
            raise CommandError(
                "Invitation or delivery failed. "
                "Check restricted operational diagnostics."
            ) from exc

        self.stdout.write(self.style.SUCCESS(f"Invitation issued: {principal_id}"))
