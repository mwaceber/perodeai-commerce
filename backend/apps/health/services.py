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

                    AND to_regclass(
                        'tenancy.organization_settings'
                    ) IS NOT NULL

                    AND to_regclass(
                        'tenancy.employee_invitations'
                    ) IS NOT NULL

                    AND to_regclass(
                        'tenancy.ownership_transfers'
                    ) IS NOT NULL

                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_class AS relation
                        JOIN pg_catalog.pg_namespace AS namespace
                          ON namespace.oid = relation.relnamespace
                        WHERE namespace.nspname = 'operations'
                          AND relation.relname = 'onboarding_requests'
                          AND relation.relkind IN ('r', 'p')
                    )

                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_class AS relation
                        JOIN pg_catalog.pg_namespace AS namespace
                          ON namespace.oid = relation.relnamespace
                        WHERE namespace.nspname = 'governance'
                          AND relation.relname = 'organization_events'
                          AND relation.relkind IN ('r', 'p')
                    )

                    AND to_regprocedure(
                        'tenancy.customer_onboard(uuid,uuid,uuid,jsonb,uuid)'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_catalog.products'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_catalog.product_variants'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_catalog.variant_prices'
                    ) IS NOT NULL

                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_class AS relation
                        JOIN pg_catalog.pg_namespace AS namespace
                          ON namespace.oid = relation.relnamespace
                        WHERE namespace.nspname = 'governance'
                          AND relation.relname = 'catalog_events'
                          AND relation.relkind IN ('r', 'p')
                    )

                    AND to_regprocedure(
                        'commerce_catalog.customer_write(uuid,uuid,uuid,text,uuid,jsonb,uuid)'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_inventory.warehouses'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_inventory.stock_balances'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_inventory.stock_movements'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_inventory.reservations'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_inventory.reconciliation'
                    ) IS NOT NULL

                    AND to_regprocedure(
                        'commerce_inventory.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_sales.sales'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_sales.sale_lines'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_sales.payment_entries'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_sales.sale_returns'
                    ) IS NOT NULL

                    AND EXISTS (
                        SELECT 1
                        FROM pg_catalog.pg_class AS relation
                        JOIN pg_catalog.pg_namespace AS namespace
                          ON namespace.oid = relation.relnamespace
                        WHERE namespace.nspname = 'commerce_crm'
                          AND relation.relname = 'customers'
                          AND relation.relkind IN ('r', 'p')
                    )

                    AND to_regclass(
                        'commerce_sales.reconciliation'
                    ) IS NOT NULL

                    AND to_regprocedure(
                        'commerce_sales.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)'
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
