from django.db import migrations

SQL = r"""
CREATE TABLE commerce_sales.reservation_bindings (
    organization_id UUID NOT NULL,

    sale_id UUID NOT NULL,

    sale_line_id UUID NOT NULL,

    reservation_id UUID NOT NULL,

    status TEXT NOT NULL DEFAULT 'active'
        CHECK (
            status IN (
                'active',
                'consumed',
                'cancelled',
                'expired'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    closed_at TIMESTAMPTZ,

    PRIMARY KEY (
        organization_id,
        sale_id,
        sale_line_id
    ),

    CHECK (
        (status = 'active')
        = (closed_at IS NULL)
    ),

    FOREIGN KEY (
        organization_id,
        sale_id,
        sale_line_id
    )
    REFERENCES commerce_sales.sale_lines (
        organization_id,
        sale_id,
        id
    ),

    FOREIGN KEY (
        organization_id,
        reservation_id
    )
    REFERENCES commerce_inventory.reservations (
        organization_id,
        id
    )
);

CREATE UNIQUE INDEX reservation_one_active_binding
ON commerce_sales.reservation_bindings (
    organization_id,
    reservation_id
)
WHERE status = 'active';

CREATE INDEX reservation_binding_sale_idx
ON commerce_sales.reservation_bindings (
    organization_id,
    sale_id,
    status
);
"""

SQL += r"""
DO $block$
BEGIN
    IF EXISTS (
        SELECT 1

        FROM commerce_sales.sale_lines AS l

        JOIN commerce_sales.sales AS s
          ON s.organization_id = l.organization_id
         AND s.id = l.sale_id

        JOIN commerce_inventory.reservations AS r
          ON r.organization_id = l.organization_id
         AND r.id = l.reservation_id

        WHERE
            (
                s.status IN ('draft', 'confirmed')
                AND (
                    r.status <> 'active'
                    OR r.warehouse_id <> s.warehouse_id
                    OR r.lot_id <> l.lot_id
                    OR r.quantity <> l.quantity
                )
            )
            OR
            (
                s.status = 'completed'
                AND (
                    r.status <> 'consumed'
                    OR r.resolved_operation_id
                        IS DISTINCT FROM
                        l.inventory_operation_id
                )
            )
    ) THEN
        RAISE EXCEPTION
            'Existing reservation relationships require review';
    END IF;
END;
$block$;


INSERT INTO commerce_sales.reservation_bindings (
    organization_id,
    sale_id,
    sale_line_id,
    reservation_id,
    status,
    created_at,
    closed_at
)
SELECT
    l.organization_id,
    l.sale_id,
    l.id,
    l.reservation_id,

    CASE
        WHEN s.status = 'completed' THEN 'consumed'
        WHEN s.status = 'cancelled' THEN 'cancelled'
        ELSE 'active'
    END,

    s.created_at,

    CASE
        WHEN s.status = 'completed' THEN r.resolved_at
        WHEN s.status = 'cancelled' THEN s.cancelled_at
        ELSE NULL
    END

FROM commerce_sales.sale_lines AS l

JOIN commerce_sales.sales AS s
  ON s.organization_id = l.organization_id
 AND s.id = l.sale_id

JOIN commerce_inventory.reservations AS r
  ON r.organization_id = l.organization_id
 AND r.id = l.reservation_id;
"""

SQL += r"""
ALTER TABLE commerce_inventory.inventory_operations
DROP CONSTRAINT inventory_operations_operation_type_check;

ALTER TABLE commerce_inventory.inventory_operations
ADD CONSTRAINT inventory_operations_operation_type_check
CHECK (
    operation_type IN (
        'warehouse.create',
        'warehouse.status',
        'item.create',
        'lot.create',
        'receipt',
        'issue',
        'transfer',
        'adjustment',
        'reserve',
        'release',
        'consume',
        'expire',
        'reorder.set',
        'sale.issue',
        'sale.consume',
        'sale.return',
        'correction.reverse'
    )
);


CREATE TABLE commerce_inventory.operation_reversals (
    organization_id UUID NOT NULL,

    original_operation_id UUID NOT NULL,

    reversal_operation_id UUID NOT NULL,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    PRIMARY KEY (
        organization_id,
        original_operation_id
    ),

    UNIQUE (
        organization_id,
        reversal_operation_id
    ),

    CHECK (
        original_operation_id <> reversal_operation_id
    ),

    FOREIGN KEY (
        organization_id,
        original_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id,
        id
    ),

    FOREIGN KEY (
        organization_id,
        reversal_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id,
        id
    )
);

CREATE TRIGGER inventory_reversal_immutable
BEFORE UPDATE OR DELETE
ON commerce_inventory.operation_reversals
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.reject_ledger_mutation();
"""

SQL += r"""
CREATE TABLE operations.commercial_outbox (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    source_domain TEXT NOT NULL CHECK (
        source_domain IN (
            'catalogue',
            'inventory',
            'sales'
        )
    ),

    source_id TEXT NOT NULL,

    event_type TEXT NOT NULL CHECK (
        char_length(event_type) BETWEEN 1 AND 150
    ),

    schema_version SMALLINT NOT NULL DEFAULT 1
        CHECK (schema_version > 0),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (
            status IN (
                'pending',
                'processed',
                'dead'
            )
        ),

    attempts INTEGER NOT NULL DEFAULT 0
        CHECK (attempts BETWEEN 0 AND 5),

    available_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    processed_at TIMESTAMPTZ,

    last_error_state TEXT CHECK (
        last_error_state ~ '^[A-Z0-9]{5}$'
    ),

    UNIQUE (
        source_domain,
        organization_id,
        source_id
    ),

    CHECK (
        (status = 'processed')
        = (processed_at IS NOT NULL)
    ),

    CHECK (
        status <> 'dead'
        OR attempts = 5
    )
);

CREATE INDEX commercial_outbox_pending_idx
ON operations.commercial_outbox (
    available_at,
    occurred_at,
    id
)
WHERE status = 'pending';

CREATE INDEX commercial_outbox_org_idx
ON operations.commercial_outbox (
    organization_id,
    occurred_at DESC
);
"""

SQL += r"""
CREATE TABLE operations.commercial_event_receipts (
    event_id UUID PRIMARY KEY
        REFERENCES operations.commercial_outbox(id),

    processed_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp()
);

CREATE TABLE operations.commercial_event_counts (
    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    event_day DATE NOT NULL,

    source_domain TEXT NOT NULL,

    event_type TEXT NOT NULL,

    event_count BIGINT NOT NULL DEFAULT 0
        CHECK (event_count >= 0),

    PRIMARY KEY (
        organization_id,
        event_day,
        source_domain,
        event_type
    )
);

CREATE TABLE operations.outbox_requeues (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    event_id UUID NOT NULL
        REFERENCES operations.commercial_outbox(id),

    reason TEXT NOT NULL CHECK (
        char_length(btrim(reason))
            BETWEEN 1 AND 1000
    ),

    requeued_by NAME NOT NULL DEFAULT SESSION_USER,

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp()
);

CREATE TRIGGER commercial_event_receipts_immutable
BEFORE UPDATE OR DELETE
ON operations.commercial_event_receipts
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.reject_ledger_mutation();

CREATE TRIGGER outbox_requeues_immutable
BEFORE UPDATE OR DELETE
ON operations.outbox_requeues
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.reject_ledger_mutation();


CREATE TABLE operations.worker_activity (
    task_name TEXT PRIMARY KEY CHECK (
        task_name IN (
            'outbox',
            'reservation_expiry'
        )
    ),

    successful_units BIGINT NOT NULL DEFAULT 0
        CHECK (successful_units >= 0),

    last_poll_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    last_success_at TIMESTAMPTZ
);
"""

SQL += r"""
INSERT INTO identity.principals (
    id,
    status
)
VALUES (
    '00000000-0000-4000-8000-000000000010',
    'disabled'
);
"""

SQL += r"""
DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'commerce_sales.reservation_bindings',
        'commerce_inventory.operation_reversals',
        'operations.commercial_outbox',
        'operations.commercial_event_receipts',
        'operations.commercial_event_counts',
        'operations.outbox_requeues',
        'operations.worker_activity'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE %s ENABLE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'ALTER TABLE %s FORCE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'CREATE POLICY integrity_owner_access
             ON %s
             FOR ALL TO perodeai_owner
             USING (TRUE)
             WITH CHECK (TRUE)',
            v_table
        );

        EXECUTE format(
            'REVOKE ALL ON %s
             FROM PUBLIC,
                  perodeai_app,
                  perodeai_tenant_operator,
                  perodeai_worker',
            v_table
        );
    END LOOP;
END;
$block$;

GRANT USAGE ON SCHEMA operations
TO perodeai_worker;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0002_sales_engine"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
