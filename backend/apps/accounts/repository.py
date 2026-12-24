from django.contrib.auth import get_user_model
from django.db import connection


def fetch_one(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchone()


def fetch_all(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def scalar(sql, params=()):
    row = fetch_one(sql, params)
    return row[0] if row else None


def execute(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def lookup_account(*, email=None, principal_id=None):
    row = fetch_one(
        """
        SELECT *
        FROM identity.auth_lookup(
            %s::TEXT,
            %s::UUID
        )
        """,
        [email, principal_id],
    )

    if row is None:
        return None

    user_model = get_user_model()

    return user_model(
        principal_id=row[0],
        email=row[1],
        password=row[2],
        is_active=row[3],
        email_verified_at=row[4],
        session_version=row[5],
        last_login=row[6],
    )


def record_login(user, request_id):
    return scalar(
        """
        SELECT identity.record_successful_login(
            %s, %s, %s
        )
        """,
        [
            user.pk,
            user.session_version,
            request_id,
        ],
    )


def record_event(event, principal_id, request_id):
    execute(
        """
        SELECT identity.auth_runtime_event(
            %s, %s, %s
        )
        """,
        [
            event,
            principal_id,
            request_id,
        ],
    )


def issue_reset(email, digest, request_id):
    return scalar(
        """
        SELECT identity.issue_password_reset(
            %s, %s, %s
        )
        """,
        [email, digest, request_id],
    )


def token_email(digest, purpose):
    return scalar(
        """
        SELECT identity.auth_token_email(%s, %s)
        """,
        [digest, purpose],
    )


def complete_token(
    digest,
    purpose,
    password_hash,
    request_id,
):
    return scalar(
        """
        SELECT identity.complete_auth_token(
            %s, %s, %s, %s
        )
        """,
        [
            digest,
            purpose,
            password_hash,
            request_id,
        ],
    )


def upgrade_password_hash(user, replacement):
    return scalar(
        "SELECT identity.upgrade_password_hash(%s,%s,%s,%s)",
        [user.pk, user.session_version, user.password, replacement],
    )


def change_password(user, password_hash, request_id):
    return scalar(
        """
        SELECT identity.change_account_password(
            %s, %s, %s, %s, %s
        )
        """,
        [
            user.pk,
            user.session_version,
            user.password,
            password_hash,
            request_id,
        ],
    )


def rate_hit(bucket, window_seconds, limit):
    return scalar(
        """
        SELECT identity.auth_rate_hit(
            %s, %s, %s
        )
        """,
        [
            bucket,
            window_seconds,
            limit,
        ],
    )


def invite(email, principal_id, password, digest):
    return scalar(
        """
        SELECT identity.invite_account(
            %s, %s, %s, %s
        )
        """,
        [
            email,
            principal_id,
            password,
            digest,
        ],
    )


def set_account_enabled(principal_id, enabled):
    return scalar(
        """
        SELECT identity.set_account_enabled(
            %s, %s
        )
        """,
        [principal_id, enabled],
    )
