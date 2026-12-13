from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client

from apps.accounts.security import (
    generate_token,
    normalize_email,
    rate_bucket,
    token_digest,
)
from apps.accounts.serializers import LoginSerializer


def test_authentication_backend_enabled():
    assert (
        "apps.accounts.backends."
        "PerodeAIAuthenticationBackend" in settings.AUTHENTICATION_BACKENDS
    )


def test_session_authentication_enabled():
    assert (
        "rest_framework.authentication.SessionAuthentication"
        in settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"]
    )


def test_argon2_is_preferred_hasher():
    assert settings.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")


def test_email_normalization():
    assert normalize_email("  EXAMPLE@Example.COM ") == "example@example.com"


def test_generated_tokens_are_unique():
    first = generate_token()
    second = generate_token()

    assert len(first) == 43
    assert len(second) == 43
    assert first != second


def test_token_digest():
    token = generate_token()

    digest = token_digest(token)

    assert len(digest) == 64
    assert digest != token
    assert digest == token_digest(token)


def test_rate_bucket_is_deterministic():
    first = rate_bucket(
        "login",
        "identifier",
        "example@example.com",
    )

    second = rate_bucket(
        "login",
        "identifier",
        "example@example.com",
    )

    assert first == second
    assert len(first) == 64


def test_rate_bucket_domain_separation():
    login_bucket = rate_bucket(
        "login",
        "identifier",
        "example@example.com",
    )

    recovery_bucket = rate_bucket(
        "reset-request",
        "identifier",
        "example@example.com",
    )

    assert login_bucket != recovery_bucket


def test_session_version_changes_authentication_hash():
    user = get_user_model()(
        principal_id=uuid4(),
        email="test@example.com",
        password="encoded-password",
    )

    original = user.get_session_auth_hash()

    user.session_version = uuid4()

    assert user.get_session_auth_hash() != original


def test_password_changes_session_hash():
    user = get_user_model()(
        principal_id=uuid4(),
        email="test@example.com",
        password="first-encoded-password",
    )

    original = user.get_session_auth_hash()

    user.password = "second-encoded-password"

    assert user.get_session_auth_hash() != original


def test_password_whitespace_is_preserved():
    serializer = LoginSerializer(
        data={
            "email": "test@example.com",
            "password": " password with spaces ",
        }
    )

    assert serializer.is_valid()

    assert serializer.validated_data["password"] == " password with spaces "


def test_login_requires_csrf():
    client = Client(enforce_csrf_checks=True)

    response = client.post(
        "/api/v1/auth/login/",
        data={
            "email": "test@example.com",
            "password": "TestPassword-2026!",
        },
        content_type="application/json",
    )

    assert response.status_code == 403

    assert response.json()["error"]["code"] == "csrf_failed"


def test_anonymous_identity_is_denied():
    response = Client().get("/api/v1/auth/me/")

    assert response.status_code == 403


def test_anonymous_organizations_are_denied():
    response = Client().get("/api/v1/organizations/")

    assert response.status_code == 403


def test_csrf_bootstrap():
    client = Client(enforce_csrf_checks=True)

    response = client.get("/api/v1/auth/csrf/")

    assert response.status_code == 200

    assert response.json()["csrf_token"]

    assert settings.CSRF_COOKIE_NAME in response.cookies

    assert response["Cache-Control"] == "no-store"
