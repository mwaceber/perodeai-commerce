from django.db import migrations

SQL = r"""
CREATE DOMAIN commerce_sales.money_amount
AS NUMERIC(28, 2)
CHECK (
    VALUE >= 0
    AND VALUE <> 'NaN'::NUMERIC
);
"""

SQL += r"""
CREATE TABLE commerce_crm.customers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    display_name TEXT NOT NULL CHECK (
        char_length(btrim(display_name))
            BETWEEN 1 AND 200
    ),

    external_reference TEXT CHECK (
        char_length(btrim(external_reference))
            BETWEEN 1 AND 128
    ),

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id,
        external_reference
    )
);

CREATE INDEX customers_org_name_idx
ON commerce_crm.customers (
    organization_id, display_name, id
);
"""

SQL += r"""
CREATE TABLE commerce_sales.receipt_counters (
    organization_id UUID PRIMARY KEY
        REFERENCES tenancy.organizations(id),

    last_number BIGINT NOT NULL DEFAULT 0
        CHECK (
            last_number BETWEEN 0 AND 999999999999
        )
);
"""

SQL += r"""
CREATE TABLE commerce_sales.sales (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    branch_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    customer_id UUID,

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (
            status IN (
                'draft',
                'confirmed',
                'completed',
                'cancelled'
            )
        ),

    currency_code TEXT NOT NULL
        CHECK (currency_code ~ '^[A-Z]{3}$'),

    settlement_scale SMALLINT NOT NULL
        CHECK (settlement_scale IN (0, 2)),

    gross_amount commerce_sales.money_amount
        NOT NULL DEFAULT 0,

    line_discount_total commerce_sales.money_amount
        NOT NULL DEFAULT 0,

    transaction_discount commerce_sales.money_amount
        NOT NULL DEFAULT 0,

    net_amount NUMERIC(28, 2)
        GENERATED ALWAYS AS (
            gross_amount
            - line_discount_total
            - transaction_discount
        ) STORED,

    receipt_number BIGINT CHECK (
        receipt_number BETWEEN 1 AND 999999999999
    ),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    confirmed_at TIMESTAMPTZ,

    completed_at TIMESTAMPTZ,

    cancelled_at TIMESTAMPTZ,

    completed_by UUID
        REFERENCES identity.principals(id),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, receipt_number),

    CHECK (
        line_discount_total + transaction_discount
            <= gross_amount
    ),

    CHECK (
        status NOT IN ('confirmed', 'completed')
        OR confirmed_at IS NOT NULL
    ),

    CHECK (
        (
            status = 'completed'
            AND receipt_number IS NOT NULL
            AND completed_at IS NOT NULL
            AND completed_by IS NOT NULL
        )
        OR
        (
            status <> 'completed'
            AND receipt_number IS NULL
            AND completed_at IS NULL
            AND completed_by IS NULL
        )
    ),

    CHECK (
        (status = 'cancelled')
        = (cancelled_at IS NOT NULL)
    ),

    FOREIGN KEY (
        organization_id, branch_id
    )
    REFERENCES tenancy.branches (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id, warehouse_id
    )
    REFERENCES commerce_inventory.warehouses (
        organization_id, id
    ),

    FOREIGN KEY (
        organization_id, customer_id
    )
    REFERENCES commerce_crm.customers (
        organization_id, id
    )
);

CREATE INDEX sales_org_branch_time_idx
ON commerce_sales.sales (
    organization_id,
    branch_id,
    created_at DESC,
    id
);

CREATE INDEX sales_org_customer_idx
ON commerce_sales.sales (
    organization_id,
    customer_id,
    created_at DESC
);
"""

SQL += r"""
ALTER TABLE commerce_inventory.warehouses
ADD CONSTRAINT warehouses_org_branch_id_unique
UNIQUE (
    organization_id, branch_id, id
);

ALTER TABLE commerce_sales.sales
ADD CONSTRAINT sales_warehouse_branch_fk
FOREIGN KEY (
    organization_id,
    branch_id,
    warehouse_id
)
REFERENCES commerce_inventory.warehouses (
    organization_id,
    branch_id,
    id
);
"""

SQL += r"""
CREATE TABLE commerce_sales.sale_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    sale_id UUID NOT NULL,

    line_number INTEGER NOT NULL
        CHECK (line_number BETWEEN 1 AND 100),

    variant_id UUID NOT NULL,

    lot_id UUID NOT NULL,

    reservation_id UUID,

    product_name TEXT NOT NULL,

    variant_name TEXT NOT NULL,

    sku TEXT NOT NULL,

    unit_code TEXT NOT NULL
        REFERENCES commerce_catalog.units_of_measure(code),

    price_revision BIGINT NOT NULL,

    quantity commerce_inventory.quantity
        NOT NULL CHECK (quantity > 0),

    unit_price commerce_inventory.unit_cost
        NOT NULL,

    gross_amount commerce_sales.money_amount
        NOT NULL,

    line_discount commerce_sales.money_amount
        NOT NULL DEFAULT 0,

    allocated_discount commerce_sales.money_amount
        NOT NULL DEFAULT 0,

    net_amount NUMERIC(28, 2)
        GENERATED ALWAYS AS (
            gross_amount
            - line_discount
            - allocated_discount
        ) STORED,

    cogs commerce_inventory.stock_value,

    inventory_operation_id UUID,

    UNIQUE (organization_id, sale_id, id),

    UNIQUE (
        organization_id, sale_id, line_number
    ),

    UNIQUE (
        organization_id, sale_id, lot_id
    ),

    UNIQUE (
        organization_id, inventory_operation_id
    ),

    CHECK (
        line_discount + allocated_discount
            <= gross_amount
    ),

    CHECK (
        (cogs IS NULL)
        = (inventory_operation_id IS NULL)
    ),

    FOREIGN KEY (organization_id, sale_id)
        REFERENCES commerce_sales.sales (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        ),

    FOREIGN KEY (
        organization_id,
        variant_id,
        price_revision
    )
    REFERENCES commerce_catalog.variant_prices (
        organization_id,
        variant_id,
        revision
    ),

    FOREIGN KEY (organization_id, lot_id)
        REFERENCES commerce_inventory.inventory_lots (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, reservation_id)
        REFERENCES commerce_inventory.reservations (
            organization_id, id
        ),

    FOREIGN KEY (
        organization_id, inventory_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    )
);

CREATE INDEX sale_lines_variant_idx
ON commerce_sales.sale_lines (
    organization_id, variant_id, sale_id
);
"""

SQL += r"""
CREATE TABLE commerce_sales.sale_returns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    sale_id UUID NOT NULL,

    sale_line_id UUID NOT NULL,

    quantity commerce_inventory.quantity
        NOT NULL CHECK (quantity > 0),

    credit_amount commerce_sales.money_amount
        NOT NULL,

    allocated_original_cost
        commerce_inventory.stock_value NOT NULL,

    restock BOOLEAN NOT NULL,

    cogs_reversed NUMERIC(28, 6)
        GENERATED ALWAYS AS (
            CASE
                WHEN restock
                THEN allocated_original_cost
                ELSE 0::NUMERIC
            END
        ) STORED,

    inventory_operation_id UUID,

    reason TEXT NOT NULL CHECK (
        char_length(btrim(reason))
            BETWEEN 1 AND 1000
    ),

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id,
        inventory_operation_id
    ),

    CHECK (
        restock
        = (inventory_operation_id IS NOT NULL)
    ),

    FOREIGN KEY (
        organization_id, sale_id, sale_line_id
    )
    REFERENCES commerce_sales.sale_lines (
        organization_id, sale_id, id
    ),

    FOREIGN KEY (
        organization_id, inventory_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    )
);

CREATE INDEX sale_returns_line_idx
ON commerce_sales.sale_returns (
    organization_id, sale_id, sale_line_id
);
"""

SQL += r"""
CREATE TABLE commerce_sales.payment_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    sale_id UUID NOT NULL,

    entry_type TEXT NOT NULL
        CHECK (
            entry_type IN ('payment', 'refund')
        ),

    method TEXT NOT NULL CHECK (
        method IN (
            'cash',
            'mobile_money',
            'bank_transfer',
            'card'
        )
    ),

    amount commerce_sales.money_amount
        NOT NULL CHECK (amount > 0),

    external_reference TEXT CHECK (
        char_length(btrim(external_reference))
            BETWEEN 1 AND 128
    ),

    original_payment_id UUID,

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    reason TEXT NOT NULL DEFAULT ''
        CHECK (char_length(reason) <= 1000),

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (organization_id, sale_id, id),

    CHECK (
        method = 'cash'
        OR external_reference IS NOT NULL
    ),

    CHECK (
        (
            entry_type = 'payment'
            AND original_payment_id IS NULL
        )
        OR
        (
            entry_type = 'refund'
            AND original_payment_id IS NOT NULL
            AND char_length(btrim(reason)) > 0
        )
    ),

    FOREIGN KEY (organization_id, sale_id)
        REFERENCES commerce_sales.sales (
            organization_id, id
        ),

    FOREIGN KEY (
        organization_id,
        sale_id,
        original_payment_id
    )
    REFERENCES commerce_sales.payment_entries (
        organization_id, sale_id, id
    )
);

CREATE UNIQUE INDEX payment_external_reference_unique
ON commerce_sales.payment_entries (
    organization_id,
    method,
    external_reference
)
WHERE external_reference IS NOT NULL;

CREATE INDEX payment_entries_sale_idx
ON commerce_sales.payment_entries (
    organization_id, sale_id, occurred_at, id
);
"""

SQL += r"""
CREATE TABLE commerce_sales.sale_commands (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    request_id UUID,

    idempotency_key UUID NOT NULL,

    action TEXT NOT NULL CHECK (
        action IN (
            'customer.create',
            'draft.create',
            'confirm',
            'complete',
            'cancel',
            'payment.record',
            'return.record',
            'refund.record'
        )
    ),

    request_payload JSONB NOT NULL CHECK (
        jsonb_typeof(request_payload) = 'object'
    ),

    result_payload JSONB,

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (
        organization_id,
        actor_principal_id,
        idempotency_key
    )
);

CREATE TABLE commerce_sales.sale_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    sale_id UUID NOT NULL,

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    request_id UUID,

    event_type TEXT NOT NULL,

    entity_id UUID,

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    FOREIGN KEY (organization_id, sale_id)
        REFERENCES commerce_sales.sales (
            organization_id, id
        )
);

CREATE INDEX sale_events_time_idx
ON commerce_sales.sale_events (
    organization_id, sale_id, occurred_at DESC, id
);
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
        'sale.return'
    )
);
"""

SQL += r"""
CREATE FUNCTION commerce_sales.reject_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    RAISE EXCEPTION
        'Commercial history is immutable'
        USING ERRCODE = '55000';
END;
$function$;


CREATE TRIGGER payment_entries_immutable
BEFORE UPDATE OR DELETE
ON commerce_sales.payment_entries
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.reject_mutation();


CREATE TRIGGER sale_returns_immutable
BEFORE UPDATE OR DELETE
ON commerce_sales.sale_returns
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.reject_mutation();


CREATE TRIGGER sale_events_immutable
BEFORE UPDATE OR DELETE
ON commerce_sales.sale_events
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.reject_mutation();


CREATE FUNCTION commerce_sales.guard_sale()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Sales cannot be deleted'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.status IN ('completed', 'cancelled') THEN
        RAISE EXCEPTION
            'Finalized sale is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF NEW.status <> OLD.status
       AND NOT (
           (
               OLD.status = 'draft'
               AND NEW.status IN (
                   'confirmed', 'cancelled'
               )
           )
           OR
           (
               OLD.status = 'confirmed'
               AND NEW.status IN (
                   'completed', 'cancelled'
               )
           )
       )
    THEN
        RAISE EXCEPTION 'Invalid sale transition'
            USING ERRCODE = '22023';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sales_lifecycle_guard
BEFORE UPDATE OR DELETE
ON commerce_sales.sales
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.guard_sale();


CREATE FUNCTION commerce_sales.guard_sale_line()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_status TEXT;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Sale lines cannot be deleted'
            USING ERRCODE = '55000';
    END IF;

    SELECT status
    INTO STRICT v_status

    FROM commerce_sales.sales

    WHERE organization_id = NEW.organization_id
      AND id = NEW.sale_id;

    IF v_status IN ('completed', 'cancelled') THEN
        RAISE EXCEPTION
            'Finalized sale line is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF TG_OP = 'INSERT'
       AND v_status <> 'draft'
    THEN
        RAISE EXCEPTION 'Sale line creation denied'
            USING ERRCODE = '55000';
    END IF;

    IF TG_OP = 'UPDATE' THEN

        IF OLD.organization_id <> NEW.organization_id
           OR OLD.sale_id <> NEW.sale_id
           OR OLD.id <> NEW.id
        THEN
            RAISE EXCEPTION 'Sale line identity is immutable'
                USING ERRCODE = '55000';
        END IF;

        IF v_status = 'confirmed'
            AND (
                ROW(
                    NEW.variant_id,
                    NEW.lot_id,
                    NEW.reservation_id,
                    NEW.line_number,
                    NEW.product_name,
                    NEW.variant_name,
                    NEW.sku,
                    NEW.unit_code,
                    NEW.price_revision,
                    NEW.quantity,
                    NEW.unit_price,
                    NEW.gross_amount,
                    NEW.line_discount,
                    NEW.allocated_discount
                )
                IS DISTINCT FROM
                ROW(
                    OLD.variant_id,
                    OLD.lot_id,
                    OLD.reservation_id,
                    OLD.line_number,
                    OLD.product_name,
                    OLD.variant_name,
                    OLD.sku,
                    OLD.unit_code,
                    OLD.price_revision,
                    OLD.quantity,
                    OLD.unit_price,
                    OLD.gross_amount,
                    OLD.line_discount,
                    OLD.allocated_discount
                )
                OR OLD.inventory_operation_id IS NOT NULL
            )
            THEN
                RAISE EXCEPTION
                    'Confirmed sale line is immutable'
                    USING ERRCODE = '55000';
        END IF;
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sale_lines_guard
BEFORE INSERT OR UPDATE OR DELETE
ON commerce_sales.sale_lines
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.guard_sale_line();


CREATE FUNCTION commerce_sales.protect_command()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Command history is immutable'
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
        RAISE EXCEPTION 'Command history is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sale_commands_guard
BEFORE UPDATE OR DELETE
ON commerce_sales.sale_commands
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.protect_command();
"""

SQL += r"""
DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'receipt_counters',
        'sales',
        'sale_lines',
        'sale_returns',
        'payment_entries',
        'sale_commands',
        'sale_events'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE commerce_sales.%I
             ENABLE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'ALTER TABLE commerce_sales.%I
             FORCE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'CREATE POLICY sales_owner_access
             ON commerce_sales.%I
             FOR ALL TO perodeai_owner
             USING (TRUE)
             WITH CHECK (TRUE)',
            v_table
        );
    END LOOP;
END;
$block$;


ALTER TABLE commerce_crm.customers
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE commerce_crm.customers
    FORCE ROW LEVEL SECURITY;

CREATE POLICY customers_owner_access
ON commerce_crm.customers
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);


REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_sales
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON commerce_crm.customers
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_sales
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON DOMAIN commerce_sales.money_amount
FROM PUBLIC;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0002_inventory_engine"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
