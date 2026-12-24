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


def test_staff_idle_expiry_and_fixed_deadline():
    from tests.integration.test_business_management import create_actor

    client, _, _ = create_actor()
    session = client.session
    absolute = session.get_expiry_date()
    session["last_staff_activity"] -= 120
    session.save()
    response = client.get(AUTH + "me/")
    assert response.status_code == 200
    assert (
        0 < int(response["X-Session-Remaining"]) <= settings.AUTH_SESSION_IDLE_SECONDS
    )
    refreshed = client.session
    assert refreshed["last_staff_activity"] > session["last_staff_activity"]
    assert refreshed.get_expiry_date() == absolute
    refreshed.set_expiry(timezone.now() + timedelta(seconds=90))
    refreshed.save()
    assert 0 < int(client.get(AUTH + "me/")["X-Session-Remaining"]) <= 90
    refreshed["last_staff_activity"] -= settings.AUTH_SESSION_IDLE_SECONDS
    refreshed.save()
    old_cookie = client.cookies[settings.SESSION_COOKIE_NAME].value
    assert client.get(AUTH + "csrf/").status_code == 200
    assert client.get(AUTH + "me/").status_code == 403
    replay = new_client()
    replay.cookies[settings.SESSION_COOKIE_NAME] = old_cookie
    assert replay.get(ORGANIZATIONS).status_code == 403


def test_auth_rejects_unexpected_fields_before_processing():
    response = post(
        new_client(),
        "password/reset/request/",
        {"email": "unknown@example.invalid", "role": "owner"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["details"] == {"fields": ["Unexpected input."]}


@override_settings(
    AUTH_FACTOR_REQUIRED=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
def test_authenticator_recovery_replacement_and_replay():
    import pyotp
    from cryptography.fernet import Fernet

    from tests.integration import test_business_management as auth
    from tests.integration.test_integrity import database_connection

    with override_settings(AUTH_FACTOR_REQUIRED=False):
        legacy, principal, email = auth.create_actor()
    assert legacy.get(AUTH + "me/").status_code == 403

    def challenge(client):
        response = post(client, "login/", {"email": email, "password": auth.PASSWORD})
        assert response.status_code == 202
        assert client.get(AUTH + "me/").status_code == 403
        assert client.get(ORGANIZATIONS).status_code == 403
        return response.json()

    def setup(client, data):
        assert data["challenge"] == "enroll"
        otp = pyotp.TOTP(data["setup_key"])
        (email_code,) = re.findall(r"(?m)^[0-9a-f]{16}$", mail.outbox[-1].body)
        code = otp.now()
        response = post(client, "factor/", {"code": code, "email_code": email_code})
        assert response.status_code == 200
        assert client.get(AUTH + "me/").status_code == 200
        codes = response.json()["recovery_codes"]
        assert len(set(codes)) == 10
        with database_connection("perodeai_admin") as db:
            seed, hashes, granted = db.execute(
                """
                SELECT encrypted_seed,recovery_hashes,
                    has_table_privilege('perodeai_app','identity.auth_factors','SELECT')
                FROM identity.auth_factors WHERE principal_id=%s
            """,
                [principal],
            ).fetchone()
            assert data["setup_key"] not in seed and not granted
            assert token_digest(codes[0]) in hashes and codes[0] not in hashes
        return otp, code, codes

    with override_settings(AUTH_FACTOR_KEY=Fernet.generate_key().decode()):
        first = auth.new_client()
        data = challenge(first)
        otp, code, codes = setup(first, data)
        second = auth.new_client()
        assert challenge(second) == {"challenge": "verify"}
        assert post(second, "factor/", {"code": code}).status_code == 403
        assert post(second, "factor/", {"code": codes[0]}).status_code == 200
        assert first.get(AUTH + "me/").status_code == 403
        third = auth.new_client()
        challenge(third)
        assert post(third, "factor/", {"code": codes[0]}).status_code == 403
        future = otp.at(timezone.now() + timedelta(seconds=30))
        assert post(third, "factor/", {"code": future}).status_code == 200
        replacement = auth.new_client()
        challenge(replacement)
        result = post(replacement, "factor/", {"code": codes[1], "replace": True})
        assert result.status_code == 202
        assert replacement.get(AUTH + "me/").status_code == 403
        setup(replacement, result.json())
        assert third.get(AUTH + "me/").status_code == 403
        assert len(mail.outbox) >= 6
        fourth = auth.new_client()
        challenge(fourth)
        assert post(fourth, "factor/", {"code": codes[2]}).status_code == 403


def test_factor_invalid_expired_and_parallel_recovery():
    from threading import Barrier

    import pyotp
    from cryptography.fernet import Fernet

    from tests.integration import test_business_management as auth

    _, _, email = auth.create_actor()
    credentials = {"email": email, "password": auth.PASSWORD}
    with override_settings(
        AUTH_FACTOR_REQUIRED=True,
        AUTH_FACTOR_KEY=Fernet.generate_key().decode(),
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ):
        client = auth.new_client()
        setup = post(client, "login/", credentials).json()
        token = re.findall(r"(?m)^[0-9a-f]{16}$", mail.outbox[-1].body)[0]
        code = pyotp.TOTP(setup["setup_key"]).now()
        assert post(client, "factor/", {"code": code}).status_code == 403
        assert client.get(AUTH + "me/").status_code == 403
        confirmed = post(client, "factor/", {"code": code, "email_code": token})
        assert confirmed.status_code == 200
        payload = {"code": confirmed.json()["recovery_codes"][0]}
        expired = auth.new_client()
        assert post(expired, "login/", credentials).status_code == 202
        session = expired.session
        session["factor"]["expires"] = 0
        session.save()
        assert post(expired, "factor/", payload).status_code == 403

        attempts = [auth.new_client(), auth.new_client()]
        for attempt in attempts:
            assert post(attempt, "login/", credentials).status_code == 202
        ready = Barrier(2)

        def consume(attempt):
            try:
                ready.wait(timeout=10)
                return post(attempt, "factor/", payload).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(consume, attempts)) == [200, 403]
        assert sorted(a.get(AUTH + "me/").status_code for a in attempts) == [200, 403]


def test_step_up_expires_before_writes_and_preserves_the_absolute_deadline():
    import pyotp
    from cryptography.fernet import Fernet

    from tests.integration import test_business_management as auth

    _, principal, email = auth.create_actor()
    client = auth.new_client()
    with override_settings(
        AUTH_FACTOR_REQUIRED=True,
        AUTH_FACTOR_KEY=Fernet.generate_key().decode(),
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    ):
        login = post(client, "login/", {"email": email, "password": auth.PASSWORD})
        totp = pyotp.TOTP(login.json()["setup_key"])
        token = re.findall(r"(?m)^[0-9a-f]{16}$", mail.outbox[-1].body)[0]
        code = totp.now()
        enrollment = post(client, "factor/", {"code": code, "email_code": token})
        recovery = enrollment.json()["recovery_codes"][0]
        session = client.session
        original = session.session_key
        deadline = session.get_expiry_date()
        session["factor_verified_at"] -= settings.AUTH_FACTOR_FRESH_SECONDS
        session.save()
        payload = auth.business_payload()
        headers = {
            "HTTP_IDEMPOTENCY_KEY": str(uuid4()),
            "HTTP_WORKSPACE_ACTOR": str(principal),
        }
        url = ORGANIZATIONS + "onboard/"
        denied = auth.write(client, url, payload, **headers)
        assert (
            denied.status_code == 403
            and denied.json()["error"]["code"] == "verification_required"
        )
        assert client.get(ORGANIZATIONS).json() == []
        assert post(client, "step-up/", {"code": recovery}).status_code == 400
        assert post(client, "step-up/", {"code": code}).status_code == 403
        assert (
            client.post(
                AUTH + "step-up/", data={"code": code}, content_type="application/json"
            ).status_code
            == 403
        )
        assert auth.write(client, url, payload, **headers).status_code == 403
        fresh = totp.at(timezone.now() + timedelta(seconds=30))
        assert post(client, "step-up/", {"code": fresh}).status_code == 204
        assert (
            client.session.session_key != original
            and client.session.get_expiry_date() == deadline
        )
        assert post(client, "step-up/", {"code": fresh}).status_code == 403
        assert (
            auth.write(
                client,
                url,
                payload,
                **(headers | {"HTTP_WORKSPACE_ACTOR": str(uuid4())}),
            ).status_code
            == 403
        )
        assert auth.write(client, url, payload, **headers).status_code == 201
        assert auth.write(client, url, payload, **headers).status_code == 200
        assert len(client.get(ORGANIZATIONS).json()) == 1
        session = client.session
        del session["factor_verified_at"]
        session.save()
        assert auth.write(client, url, payload, **headers).status_code == 403
        assert post(client, "logout/", {}).status_code == 204


def test_legacy_password_upgrade_is_salted_and_cannot_overwrite_newer_credentials():
    from django.contrib.auth.hashers import check_password, make_password

    from tests.integration import test_business_management as auth
    from tests.integration.test_integrity import database_connection

    _, principal, email = auth.create_actor()
    _, other, _ = auth.create_actor()
    initial = repository.lookup_account(principal_id=principal).password
    second = repository.lookup_account(principal_id=other).password
    assert initial.startswith("argon2$argon2id$") and second.startswith(
        "argon2$argon2id$"
    )
    assert initial.split("$")[-2] != second.split("$")[-2]
    legacy = make_password(auth.PASSWORD, hasher="pbkdf2_sha256")
    with database_connection("perodeai_admin") as db:
        db.execute(
            "UPDATE identity.auth_users SET password=%s WHERE principal_id=%s",
            [legacy, principal],
        )
    before = repository.lookup_account(principal_id=principal)
    client = auth.new_client()
    assert (
        post(
            client, "login/", {"email": email, "password": "Incorrect passphrase"}
        ).status_code
        == 403
    )
    assert repository.lookup_account(principal_id=principal).password == legacy
    assert (
        post(client, "login/", {"email": email, "password": auth.PASSWORD}).status_code
        == 200
    )
    assert client.get(AUTH + "me/").status_code == 200
    updated = repository.lookup_account(principal_id=principal)
    assert updated.password.startswith("argon2$argon2id$")
    assert check_password(auth.PASSWORD, updated.password)
    assert updated.session_version == before.session_version
    assert not repository.upgrade_password_hash(before, initial)
    assert (
        repository.lookup_account(principal_id=principal).password == updated.password
    )


def test_cross_origin_write_denied_with_valid_cookie_and_csrf():
    from tests.integration import test_business_management as auth

    client, _, _ = auth.create_actor()
    url = ORGANIZATIONS + "onboard/"
    payload = auth.business_payload()
    for origin in ("https://elsewhere.invalid", "null", "http://testserver.invalid"):
        response = auth.write(
            client, url, payload, HTTP_ORIGIN=origin, HTTP_IDEMPOTENCY_KEY=str(uuid4())
        )
        assert response.status_code == 403
        assert "Access-Control-Allow-Origin" not in response
        assert "Access-Control-Allow-Credentials" not in response
    assert client.get(ORGANIZATIONS).json() == []
    assert (
        auth.write(
            client,
            url,
            payload,
            HTTP_ORIGIN="http://testserver",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        ).status_code
        == 201
    )
