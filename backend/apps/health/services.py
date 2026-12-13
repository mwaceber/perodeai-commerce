import logging

from django.db import DatabaseError, connection

logger = logging.getLogger("perodeai.health")


def database_is_ready() -> bool:
    """
    Verify database connectivity, runtime authority
    and essential infrastructure availability.
    """

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    session_user = 'perodeai_app'

                    AND current_user = 'perodeai_app'

                    AND to_regclass(
                        'identity.principals'
                    ) IS NOT NULL

                    AND to_regclass(
                        'identity.auth_users'
                    ) IS NOT NULL

                    AND to_regclass(
                        'tenancy.organizations'
                    ) IS NOT NULL

                    AND to_regclass(
                        'platform.django_migrations'
                    ) IS NOT NULL

                    AND to_regclass(
                        'platform.django_session'
                    ) IS NOT NULL

                    AND to_regclass(
                        'identity.auth_tokens'
                    ) IS NOT NULL

                    AND to_regclass(
                        'identity.auth_rate_windows'
                    ) IS NOT NULL

                    AND to_regprocedure(
                        'identity.auth_lookup(text,uuid)'
                    ) IS NOT NULL

                """
            )

            result = cursor.fetchone()

            return bool(result and result[0])

    except DatabaseError as exc:
        logger.warning(
            "health.database.unavailable",
            extra={
                "error_type": type(exc).__name__,
            },
        )

        return False
