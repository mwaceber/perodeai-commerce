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
                    AND has_function_privilege(
                        current_user,
                        'tenancy.invitation_preview(uuid,uuid,text,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'identity.upgrade_password_hash(uuid,uuid,text,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.receiving_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.receiving_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.sku_match(uuid,uuid,uuid,uuid,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.catalogue_queue(uuid,uuid,uuid,uuid,text,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.product_request_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
                        'EXECUTE'
                    )
                    AND NOT has_function_privilege(
                        current_user,
                        'platform.activate_product(uuid,uuid,uuid,uuid,platform.catalogue_requests)',
                        'EXECUTE'
                    )
                    AND NOT has_table_privilege(current_user, 'platform.catalogue_requests', 'SELECT')
                    AND has_function_privilege(
                        current_user,
                        'platform.branch_stock_read(uuid,uuid,uuid,uuid,text,uuid,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.branch_stock_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.catalogue_review(uuid,uuid,uuid,uuid,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.catalogue_edit(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.stock_history(uuid,uuid,uuid,uuid,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.shop_public(text,text,jsonb)',
                        'EXECUTE'
                    )
                    AND NOT has_function_privilege(
                        current_user,
                        'platform.shop_public_base(text,text,jsonb)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'identity.factor_state(uuid,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'identity.factor_commit(uuid,uuid,uuid,bigint,text,text,text[],boolean)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.counter_options(uuid,uuid,uuid,uuid,uuid,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.counter_customers(uuid,uuid,uuid,uuid,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.counter_receipts(uuid,uuid,uuid,uuid,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.catalog_below(text,jsonb,numeric,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.products_below(uuid,uuid,uuid,uuid,text,numeric,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.journey_review(uuid,uuid,uuid,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.record_signals(uuid,uuid,uuid,uuid,uuid,jsonb)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.review_queue(uuid,uuid,uuid,uuid,text,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.classify_review(uuid,uuid,uuid,uuid,uuid,uuid,integer,text)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.inbound_orders(uuid,uuid,uuid,uuid,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.buyer_history(uuid,uuid,uuid,uuid,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.buyer_features(uuid,uuid,uuid,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.channel_records(uuid,uuid,uuid,uuid,text,text,text,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.channel_features(uuid,uuid,uuid,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.planning_features(uuid,uuid,uuid,uuid)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.sku_history(uuid,uuid,uuid,uuid,text,uuid,uuid)',
                        'EXECUTE'
                    )
                    AND NOT has_function_privilege(
                        current_user,
                        'analytics.sku_days(uuid,uuid,uuid,text,date)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.day_review(uuid,uuid,uuid,uuid,date,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'analytics.trading_day(uuid,uuid,uuid,uuid,date,uuid,integer)',
                        'EXECUTE'
                    )
                    AND has_function_privilege(
                        current_user,
                        'platform.reviewed_sale(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
                        'EXECUTE'
                    )
                    AND to_regclass('commerce_finance.reconciliation') IS NOT NULL
                    AND has_function_privilege(
                        current_user,
                        'commerce_finance.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)',
                        'EXECUTE'
                    )
                    AND to_regclass(
                        'commerce_procurement.purchase_orders'
                    ) IS NOT NULL
                    
                    AND to_regclass(
                        'commerce_procurement.purchase_order_lines'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_procurement.goods_receipts'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_procurement.supplier_invoices'
                    ) IS NOT NULL

                    AND to_regclass(
                        'commerce_procurement.reconciliation'
                    ) IS NOT NULL

                    AND to_regprocedure(
                        'commerce_procurement.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)'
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
