from django.db import migrations

SQL = r"""
CREATE VIEW operations.integrity_findings
WITH (security_invoker = TRUE)
AS

-- Existing inventory reconciliation.

SELECT
    organization_id,
    'inventory.balance_mismatch'::TEXT AS issue_code,
    warehouse_id::TEXT || '/' || lot_id::TEXT
        AS entity_reference

FROM commerce_inventory.reconciliation

WHERE is_consistent IS NOT TRUE


UNION ALL


-- Ledger versions must be continuous.
-- Day 008 initializes a balance at version 1.

SELECT
    b.organization_id,
    'inventory.ledger_version_mismatch',
    b.warehouse_id::TEXT || '/' || b.lot_id::TEXT

FROM commerce_inventory.stock_balances AS b

LEFT JOIN LATERAL (
    SELECT
        COUNT(*) AS movement_count,
        MIN(balance_version) AS minimum_version,
        MAX(balance_version) AS maximum_version

    FROM commerce_inventory.stock_movements AS m

    WHERE m.organization_id = b.organization_id
      AND m.warehouse_id = b.warehouse_id
      AND m.lot_id = b.lot_id
) AS x ON TRUE

WHERE b.version <> x.movement_count + 1

   OR (
       x.movement_count > 0
       AND (
           x.minimum_version <> 2
           OR x.maximum_version <> b.version
       )
   )


UNION ALL


-- Every transfer must have exactly two movements,
-- in different warehouses, with conserved value.

SELECT
    op.organization_id,
    'inventory.transfer_mismatch',
    op.id::TEXT

FROM commerce_inventory.inventory_operations AS op

LEFT JOIN LATERAL (
    SELECT
        COUNT(*) AS n,
        COUNT(DISTINCT warehouse_id) AS locations,
        COUNT(DISTINCT lot_id) AS lots,

        COUNT(*) FILTER (
            WHERE movement_type = 'transfer_out'
        ) AS outgoing,

        COUNT(*) FILTER (
            WHERE movement_type = 'transfer_in'
        ) AS incoming,

        COALESCE(SUM(quantity_delta), 0) AS quantity,
        COALESCE(SUM(reserved_delta), 0) AS reserved,
        COALESCE(SUM(value_delta), 0) AS value

    FROM commerce_inventory.stock_movements AS m

    WHERE m.organization_id = op.organization_id
      AND m.operation_id = op.id
) AS x ON TRUE

WHERE op.operation_type = 'transfer'

AND (
    x.n <> 2
    OR x.locations <> 2
    OR x.lots <> 1
    OR x.outgoing <> 1
    OR x.incoming <> 1
    OR x.quantity <> 0
    OR x.reserved <> 0
    OR x.value <> 0
)


UNION ALL


-- Persisted incomplete operation headers.

SELECT
    organization_id,
    'inventory.incomplete_operation',
    id::TEXT

FROM commerce_inventory.inventory_operations

WHERE result_payload IS NULL


UNION ALL


SELECT
    organization_id,
    'sales.incomplete_command',
    id::TEXT

FROM commerce_sales.sale_commands

WHERE result_payload IS NULL


UNION ALL


-- Existing sales reconciliation.

SELECT
    organization_id,
    'sales.transaction_mismatch',
    sale_id::TEXT

FROM commerce_sales.reconciliation

WHERE is_consistent IS NOT TRUE


UNION ALL


-- Sale-line identity and historical price accuracy.

SELECT
    l.organization_id,
    'sales.line_snapshot_mismatch',
    l.id::TEXT

FROM commerce_sales.sale_lines AS l

JOIN commerce_sales.sales AS s
  ON s.organization_id = l.organization_id
 AND s.id = l.sale_id

JOIN commerce_inventory.inventory_lots AS lot
  ON lot.organization_id = l.organization_id
 AND lot.id = l.lot_id

JOIN commerce_inventory.inventory_items AS item
  ON item.organization_id = lot.organization_id
 AND item.id = lot.item_id

JOIN commerce_catalog.variant_prices AS p
  ON p.organization_id = l.organization_id
 AND p.variant_id = l.variant_id
 AND p.revision = l.price_revision

WHERE l.variant_id <> item.variant_id
   OR l.unit_price <> p.selling_price
   OR s.currency_code <> p.currency_code

   OR l.gross_amount <> round(
       l.quantity * l.unit_price,
       s.settlement_scale
   )


UNION ALL


-- Orphaned commercial inventory postings.

SELECT
    op.organization_id,
    'sales.orphaned_inventory_operation',
    op.id::TEXT

FROM commerce_inventory.inventory_operations AS op

WHERE op.operation_type IN (
    'sale.issue',
    'sale.consume',
    'sale.return'
)

AND (
    (
        op.operation_type IN (
            'sale.issue', 'sale.consume'
        )

        AND NOT EXISTS (
            SELECT 1
            FROM commerce_sales.sale_lines AS l
            WHERE l.organization_id = op.organization_id
              AND l.inventory_operation_id = op.id
        )
    )

    OR

    (
        op.operation_type = 'sale.return'

        AND NOT EXISTS (
            SELECT 1
            FROM commerce_sales.sale_returns AS r
            WHERE r.organization_id = op.organization_id
              AND r.inventory_operation_id = op.id
        )
    )
)


UNION ALL


-- Refunds must reference an original payment
-- and preserve its tender method.

SELECT
    r.organization_id,
    'payment.invalid_refund_reference',
    r.id::TEXT

FROM commerce_sales.payment_entries AS r

LEFT JOIN commerce_sales.payment_entries AS p
  ON p.organization_id = r.organization_id
 AND p.sale_id = r.sale_id
 AND p.id = r.original_payment_id

WHERE r.entry_type = 'refund'

AND (
    p.id IS NULL
    OR p.entry_type <> 'payment'
    OR p.method <> r.method
)


UNION ALL


-- Currency-specific settlement precision.

SELECT
    p.organization_id,
    'payment.precision_mismatch',
    p.id::TEXT

FROM commerce_sales.payment_entries AS p

JOIN commerce_sales.sales AS s
  ON s.organization_id = p.organization_id
 AND s.id = p.sale_id

WHERE p.amount <> round(
    p.amount, s.settlement_scale
)


UNION ALL


-- Receipt counters, including missing counter rows.

SELECT
    COALESCE(c.organization_id, s.organization_id),
    'sales.receipt_counter_mismatch',

    COALESCE(
        c.organization_id,
        s.organization_id
    )::TEXT

FROM commerce_sales.receipt_counters AS c

FULL JOIN (
    SELECT
        organization_id,
        COUNT(*) AS completed_count,
        MAX(receipt_number) AS highest_receipt

    FROM commerce_sales.sales

    WHERE status = 'completed'

    GROUP BY organization_id
) AS s

ON s.organization_id = c.organization_id

WHERE COALESCE(c.last_number, 0)
          <> COALESCE(s.completed_count, 0)

   OR COALESCE(c.last_number, 0)
          <> COALESCE(s.highest_receipt, 0)
"""

SQL += r"""

UNION ALL


-- Missing reservation bindings.

SELECT
    l.organization_id,
    'reservation.missing_binding',
    l.id::TEXT

FROM commerce_sales.sale_lines AS l

LEFT JOIN commerce_sales.reservation_bindings AS b
  ON b.organization_id = l.organization_id
 AND b.sale_id = l.sale_id
 AND b.sale_line_id = l.id

WHERE l.reservation_id IS NOT NULL
  AND b.sale_line_id IS NULL


UNION ALL


-- Binding state and allocation consistency.

SELECT
    b.organization_id,
    'reservation.binding_mismatch',
    b.sale_line_id::TEXT

FROM commerce_sales.reservation_bindings AS b

JOIN commerce_sales.sale_lines AS l
  ON l.organization_id = b.organization_id
 AND l.sale_id = b.sale_id
 AND l.id = b.sale_line_id

JOIN commerce_sales.sales AS s
  ON s.organization_id = b.organization_id
 AND s.id = b.sale_id

JOIN commerce_inventory.reservations AS r
  ON r.organization_id = b.organization_id
 AND r.id = b.reservation_id

WHERE l.reservation_id IS DISTINCT FROM b.reservation_id

   OR r.warehouse_id <> s.warehouse_id
   OR r.lot_id <> l.lot_id
   OR r.quantity <> l.quantity

   OR (
       b.status = 'active'
       AND (
           r.status <> 'active'
           OR s.status NOT IN ('draft', 'confirmed')
       )
   )

   OR (
       b.status = 'consumed'
       AND (
           r.status <> 'consumed'
           OR s.status <> 'completed'
           OR r.resolved_operation_id
               IS DISTINCT FROM l.inventory_operation_id
       )
   )

   OR (
       b.status = 'cancelled'
       AND s.status <> 'cancelled'
   )

   OR (
       b.status = 'expired'
       AND (
           r.status <> 'expired'
           OR s.status = 'completed'
       )
   )


UNION ALL


-- Every reversal must exactly compensate
-- its original single movement.

SELECT
    r.organization_id,
    'inventory.reversal_mismatch',
    r.reversal_operation_id::TEXT

FROM commerce_inventory.operation_reversals AS r

JOIN commerce_inventory.inventory_operations AS op
  ON op.organization_id = r.organization_id
 AND op.id = r.reversal_operation_id

WHERE op.operation_type <> 'correction.reverse'

   OR (
       op.request_payload ->> 'original_operation_id'
   ) IS DISTINCT FROM r.original_operation_id::TEXT

   OR (
       SELECT COUNT(*)
       FROM commerce_inventory.stock_movements AS m
       WHERE m.organization_id = r.organization_id
         AND m.operation_id = r.original_operation_id
   ) <> 1

   OR (
       SELECT COUNT(*)
       FROM commerce_inventory.stock_movements AS m
       WHERE m.organization_id = r.organization_id
         AND m.operation_id = r.reversal_operation_id
   ) <> 1

   OR NOT EXISTS (
       SELECT 1

       FROM commerce_inventory.stock_movements AS a

       JOIN commerce_inventory.stock_movements AS b
         ON b.organization_id = a.organization_id

       WHERE a.organization_id = r.organization_id
         AND a.operation_id = r.original_operation_id
         AND b.operation_id = r.reversal_operation_id

         AND a.warehouse_id = b.warehouse_id
         AND a.lot_id = b.lot_id
         AND a.quantity_delta = -b.quantity_delta
         AND a.value_delta = -b.value_delta
         AND a.reserved_delta = 0
         AND b.reserved_delta = 0
         AND b.balance_version = a.balance_version + 1
   )


UNION ALL


SELECT
    op.organization_id,
    'inventory.unlinked_reversal',
    op.id::TEXT

FROM commerce_inventory.inventory_operations AS op

WHERE op.operation_type = 'correction.reverse'

AND NOT EXISTS (
    SELECT 1

    FROM commerce_inventory.operation_reversals AS r

    WHERE r.organization_id = op.organization_id
      AND r.reversal_operation_id = op.id
)


UNION ALL


-- Processed events must have exactly one receipt.

SELECT
    e.organization_id,
    'outbox.receipt_mismatch',
    e.id::TEXT

FROM operations.commercial_outbox AS e

LEFT JOIN operations.commercial_event_receipts AS r
  ON r.event_id = e.id

WHERE (e.status = 'processed')
    IS DISTINCT FROM (r.event_id IS NOT NULL)


UNION ALL


-- Durable consumer projection versus processed events.

SELECT
    COALESCE(c.organization_id, x.organization_id),
    'outbox.projection_mismatch',

    concat_ws(
        '/',
        COALESCE(c.event_day, x.event_day)::TEXT,
        COALESCE(c.source_domain, x.source_domain),
        COALESCE(c.event_type, x.event_type)
    )

FROM operations.commercial_event_counts AS c

FULL JOIN (
    SELECT
        e.organization_id,

        (
            e.occurred_at AT TIME ZONE 'UTC'
        )::DATE AS event_day,

        e.source_domain,
        e.event_type,

        COUNT(*) AS expected_count

    FROM operations.commercial_outbox AS e

    JOIN operations.commercial_event_receipts AS r
      ON r.event_id = e.id

    GROUP BY
        e.organization_id,
        (
            e.occurred_at AT TIME ZONE 'UTC'
        )::DATE,
        e.source_domain,
        e.event_type
) AS x

USING (
    organization_id,
    event_day,
    source_domain,
    event_type
)

WHERE c.event_count IS DISTINCT FROM x.expected_count;
"""

SQL += r"""
CREATE VIEW operations.outbox_source_findings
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

    ELSE TRUE

END;


CREATE VIEW operations.all_integrity_findings
WITH (security_invoker = TRUE)
AS

SELECT *
FROM operations.integrity_findings

UNION ALL

SELECT *
FROM operations.outbox_source_findings;
"""

SQL += r"""
CREATE VIEW operations.commercial_operational_metrics
WITH (security_invoker = TRUE)
AS
SELECT
    (
        SELECT COUNT(*)
        FROM operations.all_integrity_findings
    ) AS integrity_findings,

    (
        SELECT COUNT(*)
        FROM operations.commercial_outbox
        WHERE status = 'pending'
    ) AS pending_events,

    (
        SELECT COUNT(*)
        FROM operations.commercial_outbox
        WHERE status = 'dead'
    ) AS dead_events,

    (
        SELECT COUNT(*)
        FROM operations.commercial_outbox
        WHERE status = 'processed'
    ) AS processed_events,

    (
        SELECT EXTRACT(
            EPOCH FROM (
                clock_timestamp() - MIN(occurred_at)
            )
        )

        FROM operations.commercial_outbox
        WHERE status = 'pending'
    ) AS oldest_pending_age_seconds,

    (
        SELECT COUNT(*)

        FROM commerce_inventory.reservations

        WHERE status = 'active'
          AND expires_at <= clock_timestamp()
    ) AS overdue_reservations;


REVOKE ALL ON
    operations.integrity_findings,
    operations.outbox_source_findings,
    operations.all_integrity_findings,
    operations.commercial_operational_metrics

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("integrity", "0002_integrity_operations"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
