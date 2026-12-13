import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from django.conf import settings
from django.core import mail
from django.db import connections
from django.test import Client, override_settings
from django.utils import timezone

from apps.accounts import repository
from apps.accounts.security import token_digest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("CI_AUTH_FIXTURES") != "1"
        or os.environ.get("GITHUB_ACTIONS") != "true",
        reason=("Requires disposable CI authentication fixtures."),
    ),
]

AUTH = "/api/v1/auth/"

ORGANIZATIONS = "/api/v1/organizations/"

ORG_ALPHA = "20000000-0000-4000-8000-000000000011"

ORG_BETA = "20000000-0000-4000-8000-000000000012"

ALPHA_PRINCIPAL = "10000000-0000-4000-8000-000000000011"

INITIAL_PASSWORD = "Violet-Forest-2026-River!"

RESET_PASSWORD = "Copper-Mountain-2026-Sky!"

FINAL_PASSWORD = "Ocean-Crystal-2026-Bridge!"


def new_client():
    return Client(enforce_csrf_checks=True)


def post(client, endpoint, payload):
    csrf_response = client.get(AUTH + "csrf/")

    assert csrf_response.status_code == 200

    csrf_token = csrf_response.json()["csrf_token"]

    return client.post(
        AUTH + endpoint,
        data=payload,
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf_token,
    )


def login_alpha(client, password):
    return post(
        client,
        "login/",
        {
            "email": "alpha@example.invalid",
            "password": password,
        },
    )


def operator_set_enabled(principal_id, enabled):
    """
    Restricted connection available exclusively
    to the disposable CI test process.
    """

    database = settings.DATABASES["default"]

    with psycopg.connect(
        dbname=database["NAME"],
        host=database["HOST"],
        port=database["PORT"],
        user="perodeai_tenant_operator",
        password=os.environ["CI_OPERATOR_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT identity.set_account_enabled(
                    %s::UUID,
                    %s
                )
                """,
                [principal_id, enabled],
            )

            assert cursor.fetchone()[0] is True


def test_complete_account_lifecycle():
    first = new_client()
    second = new_client()

    # Pending accounts cannot authenticate.

    assert (
        login_alpha(
            first,
            INITIAL_PASSWORD,
        ).status_code
        == 403
    )

    # Activate the account.

    activation = post(
        first,
        "activate/",
        {
            "token": "A" * 43,
            "password": INITIAL_PASSWORD,
        },
    )

    assert activation.status_code == 204

    # Activation tokens are single-use.

    repeated_activation = post(
        first,
        "activate/",
        {
            "token": "A" * 43,
            "password": INITIAL_PASSWORD,
        },
    )

    assert repeated_activation.status_code == 400

    # Establish two independent sessions.

    assert (
        login_alpha(
            first,
            INITIAL_PASSWORD,
        ).status_code
        == 200
    )

    assert (
        login_alpha(
            second,
            INITIAL_PASSWORD,
        ).status_code
        == 200
    )

    assert first.get(AUTH + "me/").status_code == 200

    assert second.get(AUTH + "me/").status_code == 200

    # Verify authenticated identity.

    identity = first.get(AUTH + "me/").json()

    assert identity["principal_id"] == ALPHA_PRINCIPAL

    assert identity["email_verified"] is True

    assert "password" not in identity

    # Discover authorized organizations.

    organizations = first.get(ORGANIZATIONS).json()

    assert len(organizations) == 1

    assert organizations[0]["organization_id"] == ORG_ALPHA

    # Authorized organization access.

    assert first.get(f"{ORGANIZATIONS}{ORG_ALPHA}/").status_code == 200

    # Cross-tenant access must be denied.

    assert first.get(f"{ORGANIZATIONS}{ORG_BETA}/").status_code == 403

    # Forged identity parameters must not change
    # the authenticated principal.

    assert (
        first.get(
            f"{ORGANIZATIONS}{ORG_BETA}/",
            {
                "principal_id": ("10000000-0000-4000-8000-000000000012"),
            },
        ).status_code
        == 403
    )

    # Logout without CSRF must fail.

    assert (
        first.post(
            AUTH + "logout/",
        ).status_code
        == 403
    )

    # Capture the old session identifier.

    old_session = first.cookies[settings.SESSION_COOKIE_NAME].value

    # Valid logout destroys that session.

    assert (
        post(
            first,
            "logout/",
            {},
        ).status_code
        == 204
    )

    replay = new_client()

    replay.cookies[settings.SESSION_COOKIE_NAME] = old_session

    assert replay.get(AUTH + "me/").status_code == 403

    # Another device remains authenticated.

    assert second.get(AUTH + "me/").status_code == 200

    assert (
        login_alpha(
            first,
            INITIAL_PASSWORD,
        ).status_code
        == 200
    )

    # Request a recovery token.

    recovery = new_client()

    with override_settings(
        EMAIL_BACKEND=("django.core.mail.backends.locmem.EmailBackend")
    ):
        unknown = post(
            recovery,
            "password/reset/request/",
            {
                "email": "unknown@example.invalid",
            },
        )

        known = post(
            recovery,
            "password/reset/request/",
            {
                "email": "alpha@example.invalid",
            },
        )

        assert unknown.status_code == 202
        assert known.status_code == 202
        assert unknown.json() == known.json()

        message = mail.outbox[-1]

        assert message.to == ["alpha@example.invalid"]

        match = re.search(
            r"(?m)^[A-Za-z0-9_-]{43}$",
            message.body,
        )

        assert match is not None

        recovery_token = match.group(0)

    # Complete the password reset.

    assert (
        post(
            recovery,
            "password/reset/confirm/",
            {
                "token": recovery_token,
                "password": RESET_PASSWORD,
            },
        ).status_code
        == 204
    )

    # Both previously issued sessions are invalid.

    assert first.get(AUTH + "me/").status_code == 403

    assert second.get(AUTH + "me/").status_code == 403

    # Consumed recovery tokens cannot be reused.

    assert (
        post(
            recovery,
            "password/reset/confirm/",
            {
                "token": recovery_token,
                "password": FINAL_PASSWORD,
            },
        ).status_code
        == 400
    )

    # Previous credentials no longer work.

    assert (
        login_alpha(
            first,
            INITIAL_PASSWORD,
        ).status_code
        == 403
    )

    assert (
        login_alpha(
            first,
            RESET_PASSWORD,
        ).status_code
        == 200
    )

    # Authenticated password change.

    assert (
        post(
            first,
            "password/change/",
            {
                "current_password": RESET_PASSWORD,
                "new_password": FINAL_PASSWORD,
            },
        ).status_code
        == 204
    )

    assert first.get(AUTH + "me/").status_code == 403

    assert (
        login_alpha(
            first,
            FINAL_PASSWORD,
        ).status_code
        == 200
    )

    # Disable the account from the operator plane.

    operator_set_enabled(
        ALPHA_PRINCIPAL,
        False,
    )

    assert first.get(AUTH + "me/").status_code == 403

    assert (
        login_alpha(
            second,
            FINAL_PASSWORD,
        ).status_code
        == 403
    )

    # Reactivation cannot restore previous sessions.

    operator_set_enabled(
        ALPHA_PRINCIPAL,
        True,
    )

    assert first.get(AUTH + "me/").status_code == 403

    assert (
        login_alpha(
            first,
            FINAL_PASSWORD,
        ).status_code
        == 200
    )

    # Verify server-side session expiration.

    session = first.session

    session.set_expiry(timezone.now() - timedelta(seconds=1))

    session.save()

    assert first.get(AUTH + "me/").status_code == 403


def test_concurrent_activation_is_single_use():
    def activate():
        try:
            client = new_client()

            response = post(
                client,
                "activate/",
                {
                    "token": "B" * 43,
                    "password": INITIAL_PASSWORD,
                },
            )

            return response.status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda _: activate(),
                range(2),
            )
        )

    assert sorted(results) == [204, 400]


def test_expired_activation_token_is_rejected():
    client = new_client()

    response = post(
        client,
        "activate/",
        {
            "token": "C" * 43,
            "password": INITIAL_PASSWORD,
        },
    )

    assert response.status_code == 400


def test_replaced_invitation_invalidates_old_token():
    client = new_client()

    old = post(
        client,
        "activate/",
        {
            "token": "D" * 43,
            "password": INITIAL_PASSWORD,
        },
    )

    assert old.status_code == 400

    replacement = post(
        client,
        "activate/",
        {
            "token": "E" * 43,
            "password": INITIAL_PASSWORD,
        },
    )

    assert replacement.status_code == 204


def test_shared_rate_limit_under_concurrency():
    bucket = token_digest(str(uuid4()))

    def attempt():
        try:
            return repository.rate_hit(
                bucket,
                3600,
                5,
            )

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(
            executor.map(
                lambda _: attempt(),
                range(12),
            )
        )

    assert results.count(True) == 5
    assert results.count(False) == 7
