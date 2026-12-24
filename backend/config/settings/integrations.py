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
    if os.getenv("DEPLOYMENT_ENV") != "production":
        raise ImproperlyConfigured(
            "Live collections require an explicit production deployment."
        )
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


def hsts_seconds():
    value = os.getenv("DJANGO_HSTS_SECONDS", "0")
    if not value.isascii() or not value.isdecimal() or len(value) > 8:
        raise ImproperlyConfigured("DJANGO_HSTS_SECONDS must be an integer.")
    if int(value) > 31536000:
        raise ImproperlyConfigured("HSTS duration exceeds one year.")
    return int(value)


def factor_key():
    from cryptography.fernet import Fernet

    value = os.getenv("DJANGO_FACTOR_KEY", "")
    if not value or value == os.getenv("DJANGO_SECRET_KEY"):
        raise ImproperlyConfigured("A dedicated DJANGO_FACTOR_KEY is required.")
    try:
        Fernet(value)
    except ValueError:
        raise ImproperlyConfigured("Invalid DJANGO_FACTOR_KEY.") from None
    return value
