from django.db import migrations

SQL = r"""
CREATE DOMAIN commerce_inventory.quantity
AS NUMERIC(20, 6)
CHECK (
    VALUE >= 0
    AND VALUE <> 'NaN'::NUMERIC
);

CREATE DOMAIN commerce_inventory.unit_cost
AS NUMERIC(18, 4)
CHECK (
    VALUE >= 0
    AND VALUE <> 'NaN'::NUMERIC
);

CREATE DOMAIN commerce_inventory.stock_value
AS NUMERIC(28, 6)
CHECK (
    VALUE >= 0
    AND VALUE <> 'NaN'::NUMERIC
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.warehouses (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    branch_id UUID NOT NULL,

    code TEXT NOT NULL CHECK (
        code ~ '^[A-Z0-9][A-Z0-9_-]{0,63}$'
    ),

    name TEXT NOT NULL CHECK (
        char_length(btrim(name))
            BETWEEN 1 AND 200
    ),

    warehouse_type TEXT NOT NULL
        DEFAULT 'general'
        CHECK (
            warehouse_type IN (
                'general',
                'retail',
                'distribution',
                'storage'
            )
        ),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, code),

    FOREIGN KEY (organization_id, branch_id)
        REFERENCES tenancy.branches (
            organization_id, id
        )
);

CREATE INDEX warehouses_branch_idx
ON commerce_inventory.warehouses (
    organization_id,
    branch_id,
    is_active
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.inventory_items (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    tracking_mode TEXT NOT NULL
        DEFAULT 'none'
        CHECK (
            tracking_mode IN (
                'none',
                'batch',
                'expiry'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, variant_id),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        )
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.inventory_lots (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    item_id UUID NOT NULL,

    lot_code TEXT NOT NULL CHECK (
        char_length(btrim(lot_code))
            BETWEEN 1 AND 128
    ),

    manufactured_on DATE,

    expires_on DATE,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id,
        item_id,
        id
    ),

    UNIQUE (
        organization_id,
        item_id,
        lot_code
    ),

    CHECK (
        manufactured_on IS NULL
        OR expires_on IS NULL
        OR expires_on >= manufactured_on
    ),

    FOREIGN KEY (organization_id, item_id)
        REFERENCES commerce_inventory.inventory_items (
            organization_id, id
        )
);

CREATE INDEX inventory_lots_expiry_idx
ON commerce_inventory.inventory_lots (
    organization_id,
    expires_on,
    item_id
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.stock_balances (
    organization_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    lot_id UUID NOT NULL,

    on_hand commerce_inventory.quantity
        NOT NULL DEFAULT 0,

    reserved commerce_inventory.quantity
        NOT NULL DEFAULT 0,

    inventory_value commerce_inventory.stock_value
        NOT NULL DEFAULT 0,

    available NUMERIC(20, 6)
        GENERATED ALWAYS AS (
            on_hand - reserved
        ) STORED,

    version BIGINT NOT NULL DEFAULT 1
        CHECK (version > 0),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    PRIMARY KEY (
        organization_id,
        warehouse_id,
        lot_id
    ),

    CHECK (reserved <= on_hand),

    CHECK (
        on_hand <> 0
        OR inventory_value = 0
    ),

    FOREIGN KEY (
        organization_id,
        warehouse_id
    )
    REFERENCES commerce_inventory.warehouses (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id,
        lot_id
    )
    REFERENCES commerce_inventory.inventory_lots (
        organization_id, id
    )
);

CREATE INDEX stock_balances_lot_idx
ON commerce_inventory.stock_balances (
    organization_id,
    lot_id,
    warehouse_id
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.inventory_operations (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    request_id UUID,

    idempotency_key UUID NOT NULL,

    operation_type TEXT NOT NULL CHECK (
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
            'reorder.set'
        )
    ),

    request_payload JSONB NOT NULL,

    result_payload JSONB,

    reason TEXT NOT NULL DEFAULT ''
        CHECK (char_length(reason) <= 1000),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id,
        actor_principal_id,
        idempotency_key
    ),

    CHECK (
        jsonb_typeof(request_payload) = 'object'
    )
);

CREATE INDEX inventory_operations_time_idx
ON commerce_inventory.inventory_operations (
    organization_id,
    occurred_at DESC,
    id
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.stock_movements (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    operation_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    lot_id UUID NOT NULL,

    movement_type TEXT NOT NULL CHECK (
        movement_type IN (
            'receipt',
            'issue',
            'transfer_out',
            'transfer_in',
            'adjustment_in',
            'adjustment_out',
            'reserve',
            'release',
            'consume',
            'expire'
        )
    ),

    quantity_delta NUMERIC(20, 6) NOT NULL,

    reserved_delta NUMERIC(20, 6) NOT NULL
        DEFAULT 0,

    value_delta NUMERIC(28, 6) NOT NULL
        DEFAULT 0,

    balance_version BIGINT NOT NULL
        CHECK (balance_version > 0),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    FOREIGN KEY (
        organization_id,
        operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id,
        warehouse_id,
        lot_id
    )
    REFERENCES commerce_inventory.stock_balances (
        organization_id,
        warehouse_id,
        lot_id
    ),

    UNIQUE (
        organization_id,
        warehouse_id,
        lot_id,
        balance_version
    ),

    CHECK (
        quantity_delta <> 'NaN'::NUMERIC
        AND reserved_delta <> 'NaN'::NUMERIC
        AND value_delta <> 'NaN'::NUMERIC
    ),

    CHECK (
        CASE movement_type

            WHEN 'receipt' THEN
                quantity_delta > 0
                AND reserved_delta = 0
                AND value_delta >= 0

            WHEN 'transfer_in' THEN
                quantity_delta > 0
                AND reserved_delta = 0
                AND value_delta >= 0

            WHEN 'adjustment_in' THEN
                quantity_delta > 0
                AND reserved_delta = 0
                AND value_delta >= 0

            WHEN 'issue' THEN
                quantity_delta < 0
                AND reserved_delta = 0
                AND value_delta <= 0

            WHEN 'transfer_out' THEN
                quantity_delta < 0
                AND reserved_delta = 0
                AND value_delta <= 0

            WHEN 'adjustment_out' THEN
                quantity_delta < 0
                AND reserved_delta = 0
                AND value_delta <= 0

            WHEN 'reserve' THEN
                quantity_delta = 0
                AND reserved_delta > 0
                AND value_delta = 0

            WHEN 'release' THEN
                quantity_delta = 0
                AND reserved_delta < 0
                AND value_delta = 0

            WHEN 'expire' THEN
                quantity_delta = 0
                AND reserved_delta < 0
                AND value_delta = 0

            WHEN 'consume' THEN
                quantity_delta < 0
                AND reserved_delta = quantity_delta
                AND value_delta <= 0

            ELSE FALSE

        END
    )
);

CREATE INDEX stock_movements_balance_idx
ON commerce_inventory.stock_movements (
    organization_id,
    warehouse_id,
    lot_id,
    occurred_at DESC,
    id
);

CREATE INDEX stock_movements_operation_idx
ON commerce_inventory.stock_movements (
    organization_id,
    operation_id
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.reservations (
    id UUID PRIMARY KEY
        DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    lot_id UUID NOT NULL,

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    quantity commerce_inventory.quantity
        NOT NULL CHECK (quantity > 0),

    status TEXT NOT NULL DEFAULT 'active'
        CHECK (
            status IN (
                'active',
                'released',
                'consumed',
                'expired'
            )
        ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    expires_at TIMESTAMPTZ NOT NULL,

    resolved_at TIMESTAMPTZ,

    created_operation_id UUID NOT NULL,

    resolved_operation_id UUID,

    UNIQUE (organization_id, id),

    CHECK (expires_at > created_at),

    CHECK (
        (
            status = 'active'
            AND resolved_at IS NULL
            AND resolved_operation_id IS NULL
        )
        OR
        (
            status <> 'active'
            AND resolved_at IS NOT NULL
            AND resolved_operation_id IS NOT NULL
        )
    ),

    FOREIGN KEY (
        organization_id,
        warehouse_id,
        lot_id
    )
    REFERENCES commerce_inventory.stock_balances (
        organization_id,
        warehouse_id,
        lot_id
    ),

    FOREIGN KEY (
        organization_id,
        created_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id,
        resolved_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    )
);

CREATE INDEX reservations_expiry_idx
ON commerce_inventory.reservations (
    organization_id,
    expires_at
)
WHERE status = 'active';

CREATE INDEX reservations_balance_idx
ON commerce_inventory.reservations (
    organization_id,
    warehouse_id,
    lot_id,
    status
);
"""

SQL += r"""
CREATE TABLE commerce_inventory.reorder_rules (
    organization_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    item_id UUID NOT NULL,

    minimum_quantity commerce_inventory.quantity
        NOT NULL DEFAULT 0,

    reorder_point commerce_inventory.quantity
        NOT NULL,

    target_quantity commerce_inventory.quantity
        NOT NULL,

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT NOW(),

    PRIMARY KEY (
        organization_id,
        warehouse_id,
        item_id
    ),

    CHECK (
        minimum_quantity <= reorder_point
        AND reorder_point <= target_quantity
    ),

    FOREIGN KEY (
        organization_id,
        warehouse_id
    )
    REFERENCES commerce_inventory.warehouses (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id,
        item_id
    )
    REFERENCES commerce_inventory.inventory_items (
        organization_id, id
    )
);
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.reject_ledger_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    RAISE EXCEPTION
        'Inventory history is immutable'
        USING ERRCODE = '55000';
END;
$function$;


CREATE TRIGGER stock_movements_immutable
BEFORE UPDATE OR DELETE
ON commerce_inventory.stock_movements
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.reject_ledger_mutation();


CREATE FUNCTION commerce_inventory.protect_operation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION
            'Inventory operation cannot be deleted'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.result_payload IS NOT NULL
       OR NEW.result_payload IS NULL
       OR (
           to_jsonb(NEW) - 'result_payload'
       ) IS DISTINCT FROM (
           to_jsonb(OLD) - 'result_payload'
       )
    THEN
        RAISE EXCEPTION
            'Completed inventory operation is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER inventory_operations_immutable
BEFORE UPDATE OR DELETE
ON commerce_inventory.inventory_operations
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.protect_operation();


CREATE TRIGGER warehouses_touch
BEFORE UPDATE
ON commerce_inventory.warehouses
FOR EACH ROW
EXECUTE FUNCTION platform.touch_updated_at();


CREATE TRIGGER reorder_rules_touch
BEFORE UPDATE
ON commerce_inventory.reorder_rules
FOR EACH ROW
EXECUTE FUNCTION platform.touch_updated_at();
"""

SQL += r"""
DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'warehouses',
        'inventory_items',
        'inventory_lots',
        'stock_balances',
        'inventory_operations',
        'stock_movements',
        'reservations',
        'reorder_rules'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE commerce_inventory.%I
             ENABLE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'ALTER TABLE commerce_inventory.%I
             FORCE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'CREATE POLICY inventory_owner_access
             ON commerce_inventory.%I
             FOR ALL TO perodeai_owner
             USING (TRUE)
             WITH CHECK (TRUE)',
            v_table
        );
    END LOOP;
END;
$block$;


REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_inventory
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_inventory
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


REVOKE ALL ON DOMAIN
    commerce_inventory.quantity,
    commerce_inventory.unit_cost,
    commerce_inventory.stock_value
FROM PUBLIC;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_catalog_security"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
