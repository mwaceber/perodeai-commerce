import os
from uuid import UUID

from django.core.exceptions import ImproperlyConfigured


def validate_collections():
    """Catch partial live deployments before traffic reaches the application."""
    flag = os.getenv("CLICKPESA_ENABLED", "0")
    if flag == "0":
        return
    if flag != "1":
        raise ImproperlyConfigured("Use 0 or 1 for CLICKPESA_ENABLED.")
    org = os.getenv("CLICKPESA_ORGANIZATION", "")
    try:
        identifier = UUID(org)
    except ValueError:
        raise ImproperlyConfigured(
            "Missing or invalid collection organization."
        ) from None
    if str(identifier) != org or not identifier.int:
        raise ImproperlyConfigured("Use a canonical collection organization UUID.")
    for field in ("CLICKPESA_API_KEY", "CLICKPESA_CLIENT_ID"):
        value = os.getenv(field, "")
        if (
            not value
            or not value.isascii()
            or not value.isprintable()
            or value.strip() != value
        ):
            raise ImproperlyConfigured(
                "Collection credentials are incomplete or malformed."
            )
