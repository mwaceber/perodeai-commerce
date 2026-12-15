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
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                          ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'platform'
                          AND relation.relname = 'django_migrations'
                          AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                          ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'identity'
                        AND relation.relname = 'principals'
                        AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                        ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'tenancy'
                        AND relation.relname = 'organizations'
                        AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                        ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'commerce_catalog'
                        AND relation.relname = 'products'
                        AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                        ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'commerce_inventory'
                        AND relation.relname = 'warehouses'
                        AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_class AS relation
                        ON relation.relnamespace = namespace.oid
                        WHERE namespace.nspname = 'commerce_sales'
                        AND relation.relname = 'sales'
                        AND relation.relkind IN ('r', 'p')
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_proc AS procedure
                          ON procedure.pronamespace = namespace.oid
                        WHERE namespace.nspname = 'commerce_inventory'
                          AND procedure.proname = 'customer_command'
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_namespace AS namespace
                        JOIN pg_catalog.pg_proc AS procedure
                          ON procedure.pronamespace = namespace.oid
                        WHERE namespace.nspname = 'commerce_sales'
                          AND procedure.proname = 'customer_command'
                    )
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
