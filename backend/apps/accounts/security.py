import hashlib
import hmac
import ipaddress
import secrets
from functools import lru_cache
from uuid import UUID

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import (
    validate_password,
)
from django.core.exceptions import (
    ValidationError as DjangoValidationError,
)
from django.db import connection
from rest_framework.exceptions import (
    Throttled,
    ValidationError,
)

from . import repository


def normalize_email(email):
    return email.strip().lower()


def generate_token():
    return secrets.token_urlsafe(32)


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@lru_cache(maxsize=1)
def dummy_password_hash():
    return make_password(secrets.token_urlsafe(32))


def validated_password_hash(password, email):
    user = get_user_model()(email=email)

    try:
        validate_password(
            password,
            user=user,
        )

    except DjangoValidationError as exc:
        raise ValidationError({"password": exc.messages}) from exc

    return make_password(password)


def request_uuid(request):
    value = getattr(
        request,
        "request_id",
        None,
    )

    return UUID(value) if value else None


def client_ip(request):
    value = request.META.get(
        "REMOTE_ADDR",
        "unknown",
    )

    try:
        address = ipaddress.ip_address(value)

        if isinstance(
            address,
            ipaddress.IPv6Address,
        ):
            if address.ipv4_mapped:
                return str(address.ipv4_mapped)

            network = ipaddress.ip_network(
                f"{address}/64",
                strict=False,
            )

            return str(network)

        return str(address)

    except ValueError:
        return "unknown"


def rate_bucket(action, dimension, value):
    message = f"auth:v1:{action}:{dimension}:{value}"

    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def enforce_rate(
    request,
    *,
    action,
    identifier=None,
    ip_limit,
    identifier_limit=None,
    window_seconds=900,
):
    # Counters must persist even when the subsequent
    # authentication operation is rejected.

    if connection.in_atomic_block or not connection.get_autocommit():
        raise RuntimeError("Authentication rate limiting requires autocommit.")

    ip_allowed = repository.rate_hit(
        rate_bucket(
            action,
            "ip",
            client_ip(request),
        ),
        window_seconds,
        ip_limit,
    )

    allowed = ip_allowed

    if ip_allowed and identifier is not None:
        if identifier_limit is None:
            raise RuntimeError("Identifier limit is required.")

        allowed = repository.rate_hit(
            rate_bucket(
                action,
                "identifier",
                identifier,
            ),
            window_seconds,
            identifier_limit,
        )

    if not allowed:
        repository.record_event(
            "auth.rate_limited",
            None,
            request_uuid(request),
        )

        raise Throttled(
            wait=window_seconds,
        )
