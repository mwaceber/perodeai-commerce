from django.db import migrations

SQL = r"""
CREATE VIEW commerce_procurement.order_position
WITH (security_invoker = TRUE)
AS
SELECT
    o.*,

    x.line_count,

    COALESCE(x.ordered_value, 0)
        AS ordered_merchandise_value,

    COALESCE(x.received_value, 0)
        AS received_merchandise_value,

    COALESCE(x.open_lines, 0)
        AS unreceived_lines,

    CASE
        WHEN o.status IN (
            'ordered', 'partially_received'
        )
         AND o.expected_delivery_date < CURRENT_DATE
        THEN TRUE
        ELSE FALSE
    END AS is_overdue

FROM commerce_procurement.purchase_orders AS o

LEFT JOIN LATERAL (
    SELECT
        COUNT(*) AS line_count,

        SUM(
            round(
                l.quantity * l.unit_cost,
                o.settlement_scale
            )
        ) AS ordered_value,

        SUM(
            round(
                l.received_quantity * l.unit_cost,
                o.settlement_scale
            )
        ) AS received_value,

        COUNT(*) FILTER (
            WHERE l.unreceived_quantity > 0
        ) AS open_lines

    FROM commerce_procurement.order_line_position AS l

    WHERE l.organization_id = o.organization_id
      AND l.purchase_order_id = o.id
) AS x ON TRUE;


CREATE VIEW commerce_procurement.supplier_performance
WITH (security_invoker = TRUE)
AS
SELECT
    organization_id,
    supplier_id,
    currency_code,

    COUNT(*) FILTER (
        WHERE ordered_at IS NOT NULL
    ) AS orders_placed,

    COUNT(*) FILTER (
        WHERE status = 'received'
    ) AS orders_received,

    COUNT(*) FILTER (
        WHERE status = 'closed_short'
    ) AS orders_closed_short,

    COUNT(*) FILTER (
        WHERE is_overdue
    ) AS overdue_orders,

    COUNT(*) FILTER (
        WHERE status = 'received'
          AND closed_at::DATE <= expected_delivery_date
    ) AS on_time_completed_orders,

    ROUND(
        100.0 * COUNT(*) FILTER (
            WHERE status = 'received'
              AND closed_at::DATE <= expected_delivery_date
        )
        / NULLIF(
            COUNT(*) FILTER (
                WHERE status = 'received'
            ),
            0
        ),
        2
    ) AS on_time_completion_percent,

    ROUND(
        AVG(
            EXTRACT(
                EPOCH FROM (closed_at - ordered_at)
            ) / 86400
        ) FILTER (
            WHERE status = 'received'
        ),
        2
    ) AS average_completion_days

FROM commerce_procurement.order_position

GROUP BY
    organization_id,
    supplier_id,
    currency_code;
"""

SQL += r"""
CREATE VIEW commerce_procurement.reconciliation
WITH (security_invoker = TRUE)
AS

SELECT
    organization_id,
    'procurement.over_receipt'::TEXT AS issue_code,
    id::TEXT AS entity_reference

FROM commerce_procurement.order_line_position

WHERE received_quantity > quantity


UNION ALL


SELECT
    organization_id,
    'procurement.order_state_mismatch',
    id::TEXT

FROM commerce_procurement.order_position

WHERE line_count = 0

   OR (
       status = 'received'
       AND unreceived_lines <> 0
   )

   OR (
       status IN ('partially_received', 'closed_short')
       AND (
           unreceived_lines = 0
           OR NOT EXISTS (
               SELECT 1

               FROM commerce_procurement.goods_receipts AS g

               WHERE g.organization_id =
                   order_position.organization_id

                 AND g.purchase_order_id =
                   order_position.id
           )
       )
   )

   OR (
       status IN (
           'draft', 'approved', 'ordered', 'cancelled'
       )

       AND EXISTS (
           SELECT 1

           FROM commerce_procurement.goods_receipts AS g

           WHERE g.organization_id =
               order_position.organization_id

             AND g.purchase_order_id =
               order_position.id
       )
   )

   OR (
       status IN (
           'approved', 'ordered', 'partially_received',
           'received', 'closed_short'
       )
       AND (
           approved_at IS NULL
           OR approved_by IS NULL
       )
   )

   OR (
       status IN (
           'ordered', 'partially_received',
           'received', 'closed_short'
       )
       AND ordered_at IS NULL
   )


UNION ALL


SELECT
    l.organization_id,
    'procurement.receipt_inventory_mismatch',
    l.id::TEXT

FROM commerce_procurement.goods_receipt_lines AS l

JOIN commerce_procurement.purchase_orders AS o
  ON o.organization_id = l.organization_id
 AND o.id = l.purchase_order_id

WHERE (
    SELECT COUNT(*)

    FROM commerce_inventory.stock_movements AS m

    WHERE m.organization_id = l.organization_id
      AND m.operation_id = l.inventory_operation_id
) <> 1

OR NOT EXISTS (
    SELECT 1

    FROM commerce_inventory.stock_movements AS m

    JOIN commerce_inventory.inventory_operations AS op
      ON op.organization_id = m.organization_id
     AND op.id = m.operation_id

    WHERE m.organization_id = l.organization_id
      AND m.operation_id = l.inventory_operation_id
      AND m.warehouse_id = o.warehouse_id
      AND m.lot_id = l.lot_id
      AND m.quantity_delta = l.quantity
      AND m.reserved_delta = 0
      AND m.value_delta = l.inventory_value
      AND m.movement_type = 'receipt'
      AND op.operation_type = 'purchase.receipt'
      AND op.request_payload ->> 'source_id' = l.id::TEXT
)


UNION ALL


SELECT
    l.organization_id,
    'procurement.receipt_variant_or_cost_mismatch',
    l.id::TEXT

FROM commerce_procurement.goods_receipt_lines AS l

JOIN commerce_procurement.purchase_order_lines AS p
  ON p.organization_id = l.organization_id
 AND p.id = l.purchase_order_line_id

JOIN commerce_inventory.inventory_lots AS lot
  ON lot.organization_id = l.organization_id
 AND lot.id = l.lot_id

JOIN commerce_inventory.inventory_items AS item
  ON item.organization_id = lot.organization_id
 AND item.id = lot.item_id

WHERE p.variant_id <> item.variant_id
   OR p.unit_cost <> l.unit_cost


UNION ALL


SELECT
    l.organization_id,
    'procurement.merchandise_value_mismatch',
    l.id::TEXT

FROM commerce_procurement.order_line_position AS l

JOIN commerce_procurement.purchase_orders AS o
  ON o.organization_id = l.organization_id
 AND o.id = l.purchase_order_id

WHERE round(
    l.received_quantity * l.unit_cost,
    o.settlement_scale
) <> (
    SELECT COALESCE(SUM(merchandise_amount), 0)

    FROM commerce_procurement.goods_receipt_lines AS g

    WHERE g.organization_id = l.organization_id
      AND g.purchase_order_line_id = l.id
)


UNION ALL


SELECT
    g.organization_id,
    'procurement.landed_cost_mismatch',
    g.id::TEXT

FROM commerce_procurement.receipt_position AS g

WHERE g.landed_total <> (
    SELECT COALESCE(SUM(amount), 0)

    FROM commerce_procurement.landed_expenses AS e

    WHERE e.organization_id = g.organization_id
      AND e.receipt_id = g.id
)

OR NOT EXISTS (
    SELECT 1
    FROM commerce_procurement.goods_receipt_lines AS l
    WHERE l.organization_id = g.organization_id
      AND l.receipt_id = g.id
)


UNION ALL


SELECT
    i.organization_id,
    'procurement.invoice_mismatch',
    i.id::TEXT

FROM commerce_procurement.invoice_position AS i

JOIN commerce_procurement.receipt_position AS g
  ON g.organization_id = i.organization_id
 AND g.id = i.receipt_id

JOIN commerce_procurement.purchase_orders AS o
  ON o.organization_id = g.organization_id
 AND o.id = g.purchase_order_id

WHERE i.amount <> g.invoice_expected
   OR i.supplier_id <> o.supplier_id
   OR i.currency_code <> o.currency_code
   OR i.paid_amount > i.amount
   OR i.credited_amount > i.amount


UNION ALL


SELECT
    l.organization_id,
    'procurement.excessive_purchase_return',
    l.id::TEXT

FROM commerce_procurement.goods_receipt_lines AS l

WHERE l.quantity < (
    SELECT COALESCE(SUM(quantity), 0)
    FROM commerce_procurement.purchase_returns AS r
    WHERE r.organization_id = l.organization_id
      AND r.receipt_line_id = l.id
)

OR l.merchandise_amount < (
    SELECT COALESCE(SUM(maximum_supplier_credit), 0)
    FROM commerce_procurement.purchase_returns AS r
    WHERE r.organization_id = l.organization_id
      AND r.receipt_line_id = l.id
)


UNION ALL


SELECT
    r.organization_id,
    'procurement.return_inventory_mismatch',
    r.id::TEXT

FROM commerce_procurement.purchase_returns AS r

JOIN commerce_procurement.goods_receipt_lines AS l
  ON l.organization_id = r.organization_id
 AND l.id = r.receipt_line_id

JOIN commerce_procurement.purchase_orders AS o
  ON o.organization_id = l.organization_id
 AND o.id = l.purchase_order_id

WHERE (
    SELECT COUNT(*)

    FROM commerce_inventory.stock_movements AS m

    WHERE m.organization_id = r.organization_id
      AND m.operation_id = r.inventory_operation_id
) <> 1

OR NOT EXISTS (
    SELECT 1

    FROM commerce_inventory.stock_movements AS m

    JOIN commerce_inventory.inventory_operations AS op
      ON op.organization_id = m.organization_id
     AND op.id = m.operation_id

    WHERE m.organization_id = r.organization_id
      AND m.operation_id = r.inventory_operation_id
      AND m.warehouse_id = o.warehouse_id
      AND m.lot_id = l.lot_id
      AND m.quantity_delta = -r.quantity
      AND m.reserved_delta = 0
      AND m.value_delta = -r.inventory_value_removed
      AND m.movement_type = 'issue'
      AND op.operation_type = 'purchase.return'
      AND op.request_payload ->> 'source_id' = r.id::TEXT
)


UNION ALL


SELECT
    c.organization_id,
    'procurement.credit_reference_mismatch',
    c.id::TEXT

FROM commerce_procurement.supplier_credits AS c

JOIN commerce_procurement.supplier_invoices AS i
  ON i.organization_id = c.organization_id
 AND i.id = c.invoice_id

JOIN commerce_procurement.purchase_returns AS r
  ON r.organization_id = c.organization_id
 AND r.id = c.purchase_return_id

JOIN commerce_procurement.goods_receipt_lines AS l
  ON l.organization_id = r.organization_id
 AND l.id = r.receipt_line_id

WHERE c.supplier_id <> i.supplier_id
   OR i.receipt_id <> l.receipt_id


UNION ALL


SELECT
    r.organization_id,
    'procurement.excessive_supplier_credit',
    r.id::TEXT

FROM commerce_procurement.purchase_returns AS r

WHERE r.maximum_supplier_credit < (
    SELECT COALESCE(SUM(amount), 0)

    FROM commerce_procurement.supplier_credits AS c

    WHERE c.organization_id = r.organization_id
      AND c.purchase_return_id = r.id
)


UNION ALL


SELECT
    op.organization_id,
    'procurement.orphaned_inventory_operation',
    op.id::TEXT

FROM commerce_inventory.inventory_operations AS op

WHERE (
    op.operation_type = 'purchase.receipt'

    AND NOT EXISTS (
        SELECT 1

        FROM commerce_procurement.goods_receipt_lines AS l

        WHERE l.organization_id = op.organization_id
          AND l.inventory_operation_id = op.id
    )
)

OR (
    op.operation_type = 'purchase.return'

    AND NOT EXISTS (
        SELECT 1

        FROM commerce_procurement.purchase_returns AS r

        WHERE r.organization_id = op.organization_id
          AND r.inventory_operation_id = op.id
    )
)


UNION ALL


SELECT
    organization_id,
    'procurement.incomplete_command',
    id::TEXT

FROM commerce_procurement.procurement_commands

WHERE result_payload IS NULL


UNION ALL


SELECT
    c.organization_id,
    'procurement.missing_outbox_event',
    c.id::TEXT

FROM commerce_procurement.procurement_commands AS c

WHERE c.result_payload IS NOT NULL

AND NOT EXISTS (
    SELECT 1

    FROM operations.commercial_outbox AS e

    WHERE e.organization_id = c.organization_id
      AND e.source_domain = 'procurement'
      AND e.source_id = c.id::TEXT
      AND e.event_type = c.action
);
"""

SQL += r"""
CREATE OR REPLACE VIEW operations.outbox_source_findings
WITH (security_invoker = TRUE)
AS
SELECT
    e.organization_id,
    'outbox.invalid_source'::TEXT AS issue_code,
    e.id::TEXT AS entity_reference

FROM operations.commercial_outbox AS e

WHERE CASE e.source_domain

    WHEN 'inventory' THEN NOT EXISTS (
        SELECT 1
        FROM commerce_inventory.inventory_operations AS op
        WHERE op.organization_id = e.organization_id
          AND op.id::TEXT = e.source_id
          AND op.operation_type = e.event_type
          AND op.result_payload IS NOT NULL
    )

    WHEN 'sales' THEN NOT EXISTS (
        SELECT 1
        FROM commerce_sales.sale_commands AS cmd
        WHERE cmd.organization_id = e.organization_id
          AND cmd.id::TEXT = e.source_id
          AND cmd.action = e.event_type
          AND cmd.result_payload IS NOT NULL
    )

    WHEN 'catalogue' THEN NOT EXISTS (
        SELECT 1
        FROM governance.catalog_events AS c
        WHERE c.organization_id = e.organization_id
          AND c.id::TEXT = e.source_id
          AND c.event = e.event_type
    )

    WHEN 'procurement' THEN NOT EXISTS (
        SELECT 1
        FROM commerce_procurement.procurement_commands AS c
        WHERE c.organization_id = e.organization_id
          AND c.id::TEXT = e.source_id
          AND c.action = e.event_type
          AND c.result_payload IS NOT NULL
    )

    ELSE TRUE

END;


CREATE OR REPLACE VIEW operations.all_integrity_findings
WITH (security_invoker = TRUE)
AS

SELECT *
FROM operations.integrity_findings

UNION ALL

SELECT *
FROM operations.outbox_source_findings

UNION ALL

SELECT *
FROM commerce_procurement.reconciliation;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.customer_read(
    p_actor UUID,
    p_session UUID,
    p_org UUID,
    p_resource TEXT,
    p_order UUID,
    p_limit INTEGER,
    p_offset INTEGER,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
    v_warehouse UUID;
    v_permission TEXT;
    v_result JSONB;
BEGIN
    v_permission := CASE

        WHEN p_resource IN (
            'orders', 'lines', 'receipts', 'receipt_lines'
        )
        THEN 'procurement.read'

        WHEN p_resource IN (
            'supplier_profiles', 'quotes',
            'order_costs', 'receipt_costs',
            'returns', 'supplier_performance'
        )
        THEN 'procurement.cost'

        WHEN p_resource IN (
            'invoices', 'payments', 'credits'
        )
        THEN 'procurement.invoice'

        ELSE NULL

    END;

    IF v_permission IS NULL THEN
        RAISE EXCEPTION 'Unknown procurement resource'
            USING ERRCODE = '22023';
    END IF;

    v_role := commerce_procurement.require_permission(
        p_actor, p_session, p_org,
        v_permission, p_request
    );

    IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 100
       OR p_offset IS NULL
       OR p_offset NOT BETWEEN 0 AND 100000
    THEN
        RAISE EXCEPTION 'Invalid pagination'
            USING ERRCODE = '22023';
    END IF;


    IF p_order IS NOT NULL THEN

        SELECT warehouse_id INTO v_warehouse

        FROM commerce_procurement.purchase_orders

        WHERE organization_id = p_org
          AND id = p_order;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Purchase order unavailable'
                USING ERRCODE = '42501';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org, p_actor, v_warehouse, FALSE
        );

    END IF;


    IF p_resource IN (
        'lines', 'receipts', 'receipt_lines',
        'receipt_costs', 'returns',
        'invoices', 'payments', 'credits'
    ) AND p_order IS NULL
    THEN
        RAISE EXCEPTION 'Purchase order identifier required'
            USING ERRCODE = '22023';
    END IF;


    CASE p_resource

    WHEN 'orders', 'order_costs' THEN

        SELECT jsonb_agg(
            CASE
                WHEN p_resource = 'orders'
                THEN to_jsonb(x) - ARRAY[
                    'ordered_merchandise_value',
                    'received_merchandise_value',
                    'payment_term_days'
                ]

                ELSE to_jsonb(x)
            END

            ORDER BY x.created_at DESC, x.id
        )

        INTO v_result

        FROM (
            SELECT o.*

            FROM commerce_procurement.order_position AS o

            WHERE o.organization_id = p_org

              AND (
                  p_order IS NULL OR o.id = p_order
              )

              AND commerce_inventory.has_branch_access(
                  p_org, p_actor, o.branch_id
              )

            ORDER BY o.created_at DESC, o.id

            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'lines' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.line_number
        )
        INTO v_result

        FROM (
            SELECT
                id,
                variant_id,
                line_number,
                sku_snapshot,
                description_snapshot,
                quantity::TEXT,
                received_quantity::TEXT,
                unreceived_quantity::TEXT

            FROM commerce_procurement.order_line_position

            WHERE organization_id = p_org
              AND purchase_order_id = p_order

            ORDER BY line_number

            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'receipts', 'receipt_costs' THEN

        SELECT jsonb_agg(
            CASE
                WHEN p_resource = 'receipts'
                THEN to_jsonb(x) - ARRAY[
                    'merchandise_total',
                    'landed_total',
                    'inventory_total',
                    'invoice_expected'
                ]

                ELSE to_jsonb(x)
            END

            ORDER BY x.received_at DESC, x.id
        )

        INTO v_result

        FROM (
            SELECT *
            FROM commerce_procurement.receipt_position
            WHERE organization_id = p_org
              AND purchase_order_id = p_order
            ORDER BY received_at DESC, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'receipt_lines' THEN

        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id)
        INTO v_result

        FROM (
            SELECT
                id, receipt_id, purchase_order_line_id,
                lot_id, quantity::TEXT

            FROM commerce_procurement.goods_receipt_lines

            WHERE organization_id = p_org
              AND purchase_order_id = p_order

            ORDER BY id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'supplier_profiles' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.supplier_id
        )
        INTO v_result

        FROM (
            SELECT *
            FROM commerce_procurement.supplier_profiles
            WHERE organization_id = p_org
            ORDER BY supplier_id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'quotes' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.quoted_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT *
            FROM commerce_procurement.supplier_quotes
            WHERE organization_id = p_org
            ORDER BY quoted_at DESC, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'returns' THEN

        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id)
        INTO v_result

        FROM (
            SELECT r.*

            FROM commerce_procurement.purchase_returns AS r

            JOIN commerce_procurement.goods_receipt_lines AS l
              ON l.organization_id = r.organization_id
             AND l.id = r.receipt_line_id

            WHERE r.organization_id = p_org
              AND l.purchase_order_id = p_order

            ORDER BY r.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'invoices' THEN

        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id)
        INTO v_result

        FROM (
            SELECT i.*

            FROM commerce_procurement.invoice_position AS i

            JOIN commerce_procurement.goods_receipts AS g
              ON g.organization_id = i.organization_id
             AND g.id = i.receipt_id

            WHERE i.organization_id = p_org
              AND g.purchase_order_id = p_order

            ORDER BY i.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'payments' THEN

        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id)
        INTO v_result

        FROM (
            SELECT p.*

            FROM commerce_procurement.supplier_payments AS p

            JOIN commerce_procurement.supplier_invoices AS i
              ON i.organization_id = p.organization_id
             AND i.id = p.invoice_id

            JOIN commerce_procurement.goods_receipts AS g
              ON g.organization_id = i.organization_id
             AND g.id = i.receipt_id

            WHERE p.organization_id = p_org
              AND g.purchase_order_id = p_order

            ORDER BY p.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'credits' THEN

        SELECT jsonb_agg(to_jsonb(x) ORDER BY x.id)
        INTO v_result

        FROM (
            SELECT c.*

            FROM commerce_procurement.supplier_credits AS c

            JOIN commerce_procurement.supplier_invoices AS i
              ON i.organization_id = c.organization_id
             AND i.id = c.invoice_id

            JOIN commerce_procurement.goods_receipts AS g
              ON g.organization_id = i.organization_id
             AND g.id = i.receipt_id

            WHERE c.organization_id = p_org
              AND g.purchase_order_id = p_order

            ORDER BY c.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'supplier_performance' THEN

        IF v_role NOT IN ('owner', 'admin') THEN
            RAISE EXCEPTION
                'Organization-wide reporting denied'
                USING ERRCODE = '42501';
        END IF;

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.supplier_id
        )
        INTO v_result

        FROM (
            SELECT *
            FROM commerce_procurement.supplier_performance
            WHERE organization_id = p_org
            ORDER BY supplier_id, currency_code
            LIMIT p_limit OFFSET p_offset
        ) AS x;

    END CASE;


    RETURN COALESCE(v_result, '[]'::JSONB);
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.stringify_numbers(
    p_value JSONB
)
RETURNS JSONB
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_result JSONB;
BEGIN
    CASE jsonb_typeof(p_value)

    WHEN 'number' THEN
        RETURN to_jsonb(p_value #>> '{}');

    WHEN 'array' THEN

        SELECT COALESCE(
            jsonb_agg(
                commerce_procurement.stringify_numbers(value)
                ORDER BY ordinality
            ),
            '[]'::JSONB
        )
        INTO v_result

        FROM jsonb_array_elements(p_value)
        WITH ORDINALITY;

        RETURN v_result;

    WHEN 'object' THEN

        SELECT COALESCE(
            jsonb_object_agg(
                key,
                commerce_procurement.stringify_numbers(value)
            ),
            '{}'::JSONB
        )
        INTO v_result

        FROM jsonb_each(p_value);

        RETURN v_result;

    ELSE
        RETURN p_value;

    END CASE;
END;
$function$;


CREATE FUNCTION commerce_procurement.customer_read_exact(
    p_actor UUID,
    p_session UUID,
    p_org UUID,
    p_resource TEXT,
    p_order UUID,
    p_limit INTEGER,
    p_offset INTEGER,
    p_request UUID
)
RETURNS JSONB
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT commerce_procurement.stringify_numbers(
        commerce_procurement.customer_read(
            p_actor, p_session, p_org,
            p_resource, p_order,
            p_limit, p_offset, p_request
        )
    );
$function$;
"""

SQL += r"""
REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_procurement

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;


REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_procurement

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;


GRANT EXECUTE ON FUNCTION
    commerce_procurement.customer_command(
        UUID, UUID, UUID, UUID, TEXT, JSONB, UUID
    ),

    commerce_procurement.customer_read_exact(
        UUID, UUID, UUID, TEXT,
        UUID, INTEGER, INTEGER, UUID
    )

TO perodeai_app;


REVOKE ALL ON
    operations.outbox_source_findings,
    operations.all_integrity_findings

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("procurement", "0002_procurement_engine"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
