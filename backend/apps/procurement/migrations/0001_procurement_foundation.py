from django.db import migrations

SQL = r"""
REVOKE ALL ON SCHEMA commerce_procurement
FROM PUBLIC;

ALTER DEFAULT PRIVILEGES
FOR ROLE perodeai_owner
IN SCHEMA commerce_procurement
REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;


CREATE TABLE commerce_procurement.supplier_profiles (
    organization_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    payment_term_days INTEGER NOT NULL DEFAULT 0
        CHECK (payment_term_days BETWEEN 0 AND 365),

    expected_lead_days INTEGER NOT NULL DEFAULT 0
        CHECK (expected_lead_days BETWEEN 0 AND 365),

    purchasing_enabled BOOLEAN NOT NULL DEFAULT TRUE,

    updated_by UUID NOT NULL
        REFERENCES identity.principals(id),

    updated_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    PRIMARY KEY (organization_id, supplier_id),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_catalog.suppliers (
            organization_id, id
        )
);


CREATE TABLE commerce_procurement.supplier_quotes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    currency_code TEXT NOT NULL
        CHECK (currency_code ~ '^[A-Z]{3}$'),

    unit_cost commerce_inventory.unit_cost NOT NULL,

    minimum_quantity commerce_inventory.quantity
        NOT NULL CHECK (minimum_quantity > 0),

    valid_until DATE,

    quoted_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    UNIQUE (organization_id, id),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_procurement.supplier_profiles (
            organization_id, supplier_id
        ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        )
);

CREATE INDEX supplier_quotes_lookup_idx
ON commerce_procurement.supplier_quotes (
    organization_id, supplier_id,
    variant_id, quoted_at DESC
);
"""

SQL += r"""
CREATE TABLE commerce_procurement.purchase_orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    branch_id UUID NOT NULL,

    warehouse_id UUID NOT NULL,

    currency_code TEXT NOT NULL
        CHECK (currency_code ~ '^[A-Z]{3}$'),

    settlement_scale SMALLINT NOT NULL
        CHECK (settlement_scale IN (0, 2)),

    payment_term_days INTEGER NOT NULL
        CHECK (payment_term_days BETWEEN 0 AND 365),

    expected_delivery_date DATE NOT NULL,

    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (
            status IN (
                'draft', 'approved', 'ordered',
                'partially_received', 'received',
                'cancelled', 'closed_short'
            )
        ),

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    approved_by UUID REFERENCES identity.principals(id),

    approved_at TIMESTAMPTZ,

    ordered_at TIMESTAMPTZ,

    closed_at TIMESTAMPTZ,

    UNIQUE (organization_id, id),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_procurement.supplier_profiles (
            organization_id, supplier_id
        ),

    FOREIGN KEY (
        organization_id, branch_id, warehouse_id
    )
    REFERENCES commerce_inventory.warehouses (
        organization_id, branch_id, id
    )
);

CREATE INDEX purchase_orders_org_branch_idx
ON commerce_procurement.purchase_orders (
    organization_id, branch_id, status, created_at DESC
);


CREATE TABLE commerce_procurement.purchase_order_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    purchase_order_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    quote_id UUID,

    line_number INTEGER NOT NULL
        CHECK (line_number BETWEEN 1 AND 100),

    sku_snapshot TEXT NOT NULL,

    description_snapshot TEXT NOT NULL,

    quantity commerce_inventory.quantity NOT NULL
        CHECK (quantity > 0),

    unit_cost commerce_inventory.unit_cost NOT NULL,

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id, purchase_order_id, id
    ),

    UNIQUE (
        organization_id, purchase_order_id, line_number
    ),

    UNIQUE (
        organization_id, purchase_order_id, variant_id
    ),

    FOREIGN KEY (organization_id, purchase_order_id)
        REFERENCES commerce_procurement.purchase_orders (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, quote_id)
        REFERENCES commerce_procurement.supplier_quotes (
            organization_id, id
        )
);
"""

SQL += r"""
CREATE TABLE commerce_procurement.goods_receipts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    purchase_order_id UUID NOT NULL,

    delivery_reference TEXT NOT NULL
        CHECK (
            char_length(btrim(delivery_reference))
                BETWEEN 1 AND 128
        ),

    received_by UUID NOT NULL
        REFERENCES identity.principals(id),

    received_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id, purchase_order_id, id
    ),

    UNIQUE (
        organization_id,
        purchase_order_id,
        delivery_reference
    ),

    FOREIGN KEY (organization_id, purchase_order_id)
        REFERENCES commerce_procurement.purchase_orders (
            organization_id, id
        )
);


CREATE TABLE commerce_procurement.goods_receipt_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    purchase_order_id UUID NOT NULL,

    receipt_id UUID NOT NULL,

    purchase_order_line_id UUID NOT NULL,

    lot_id UUID NOT NULL,

    quantity commerce_inventory.quantity NOT NULL
        CHECK (quantity > 0),

    unit_cost commerce_inventory.unit_cost NOT NULL,

    merchandise_amount commerce_sales.money_amount
        NOT NULL,

    landed_expense commerce_sales.money_amount
        NOT NULL,

    inventory_value NUMERIC(28, 6)
        GENERATED ALWAYS AS (
            merchandise_amount + landed_expense
        ) STORED,

    inventory_operation_id UUID NOT NULL,

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id, receipt_id,
        purchase_order_line_id, lot_id
    ),

    UNIQUE (
        organization_id, inventory_operation_id
    ),

    FOREIGN KEY (
        organization_id, purchase_order_id, receipt_id
    )
    REFERENCES commerce_procurement.goods_receipts (
        organization_id, purchase_order_id, id
    ),

    FOREIGN KEY (
        organization_id,
        purchase_order_id,
        purchase_order_line_id
    )
    REFERENCES commerce_procurement.purchase_order_lines (
        organization_id, purchase_order_id, id
    ),

    FOREIGN KEY (organization_id, lot_id)
        REFERENCES commerce_inventory.inventory_lots (
            organization_id, id
        ),

    FOREIGN KEY (
        organization_id, inventory_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    )
);

CREATE INDEX receipt_lines_po_line_idx
ON commerce_procurement.goods_receipt_lines (
    organization_id, purchase_order_line_id
);


CREATE TABLE commerce_procurement.landed_expenses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    receipt_id UUID NOT NULL,

    expense_type TEXT NOT NULL CHECK (
        expense_type IN (
            'freight', 'handling', 'insurance',
            'nonrecoverable_duty', 'other'
        )
    ),

    amount commerce_sales.money_amount NOT NULL
        CHECK (amount > 0),

    charged_by_supplier BOOLEAN NOT NULL DEFAULT FALSE,

    description TEXT NOT NULL
        CHECK (
            char_length(btrim(description))
                BETWEEN 1 AND 500
        ),

    FOREIGN KEY (organization_id, receipt_id)
        REFERENCES commerce_procurement.goods_receipts (
            organization_id, id
        )
);
"""

SQL += r"""
CREATE TABLE commerce_procurement.supplier_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    receipt_id UUID NOT NULL,

    invoice_reference TEXT NOT NULL CHECK (
        char_length(btrim(invoice_reference))
            BETWEEN 1 AND 128
    ),

    invoice_date DATE NOT NULL,

    due_date DATE NOT NULL,

    currency_code TEXT NOT NULL
        CHECK (currency_code ~ '^[A-Z]{3}$'),

    amount commerce_sales.money_amount NOT NULL,

    created_by UUID NOT NULL
        REFERENCES identity.principals(id),

    created_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    CHECK (due_date >= invoice_date),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, receipt_id),

    UNIQUE (
        organization_id, supplier_id, invoice_reference
    ),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_procurement.supplier_profiles (
            organization_id, supplier_id
        ),

    FOREIGN KEY (organization_id, receipt_id)
        REFERENCES commerce_procurement.goods_receipts (
            organization_id, id
        )
);

CREATE INDEX supplier_invoices_due_idx
ON commerce_procurement.supplier_invoices (
    organization_id, supplier_id, due_date
);


CREATE TABLE commerce_procurement.supplier_payments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    invoice_id UUID NOT NULL,

    method TEXT NOT NULL CHECK (
        method IN (
            'cash', 'mobile_money',
            'bank_transfer', 'card'
        )
    ),

    amount commerce_sales.money_amount NOT NULL
        CHECK (amount > 0),

    external_reference TEXT,

    recorded_by UUID NOT NULL
        REFERENCES identity.principals(id),

    recorded_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    CHECK (
        external_reference IS NULL
        OR char_length(btrim(external_reference))
            BETWEEN 1 AND 128
    ),

    CHECK (
        method = 'cash'
        OR external_reference IS NOT NULL
    ),

    FOREIGN KEY (organization_id, invoice_id)
        REFERENCES commerce_procurement.supplier_invoices (
            organization_id, id
        )
);

CREATE UNIQUE INDEX supplier_payment_reference_unique
ON commerce_procurement.supplier_payments (
    organization_id, method, external_reference
)
WHERE external_reference IS NOT NULL;

CREATE INDEX supplier_payments_invoice_idx
ON commerce_procurement.supplier_payments (
    organization_id, invoice_id
);
"""

SQL += r"""
CREATE TABLE commerce_procurement.purchase_returns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    receipt_line_id UUID NOT NULL,

    quantity commerce_inventory.quantity NOT NULL
        CHECK (quantity > 0),

    inventory_value_removed commerce_inventory.stock_value
        NOT NULL,

    maximum_supplier_credit commerce_sales.money_amount
        NOT NULL,

    inventory_operation_id UUID NOT NULL,

    reason TEXT NOT NULL CHECK (
        char_length(btrim(reason))
            BETWEEN 1 AND 1000
    ),

    returned_by UUID NOT NULL
        REFERENCES identity.principals(id),

    returned_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (organization_id, id),

    UNIQUE (
        organization_id, inventory_operation_id
    ),

    FOREIGN KEY (organization_id, receipt_line_id)
        REFERENCES commerce_procurement.goods_receipt_lines (
            organization_id, id
        ),

    FOREIGN KEY (
        organization_id, inventory_operation_id
    )
    REFERENCES commerce_inventory.inventory_operations (
        organization_id, id
    )
);

CREATE INDEX purchase_returns_receipt_line_idx
ON commerce_procurement.purchase_returns (
    organization_id, receipt_line_id
);


CREATE TABLE commerce_procurement.supplier_credits (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    invoice_id UUID NOT NULL,

    purchase_return_id UUID NOT NULL,

    credit_reference TEXT NOT NULL CHECK (
        char_length(btrim(credit_reference))
            BETWEEN 1 AND 128
    ),

    amount commerce_sales.money_amount NOT NULL
        CHECK (amount > 0),

    recorded_by UUID NOT NULL
        REFERENCES identity.principals(id),

    recorded_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (
        organization_id, supplier_id, credit_reference
    ),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_procurement.supplier_profiles (
            organization_id, supplier_id
        ),

    FOREIGN KEY (organization_id, invoice_id)
        REFERENCES commerce_procurement.supplier_invoices (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, purchase_return_id)
        REFERENCES commerce_procurement.purchase_returns (
            organization_id, id
        )
);

CREATE INDEX supplier_credits_invoice_idx
ON commerce_procurement.supplier_credits (
    organization_id, invoice_id
);

CREATE INDEX supplier_credits_return_idx
ON commerce_procurement.supplier_credits (
    organization_id, purchase_return_id
);
"""

SQL += r"""
CREATE TABLE commerce_procurement.procurement_commands (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    actor_principal_id UUID NOT NULL
        REFERENCES identity.principals(id),

    request_id UUID,

    idempotency_key UUID NOT NULL,

    action TEXT NOT NULL,

    purchase_order_id UUID,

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
    ),

    FOREIGN KEY (
        organization_id, purchase_order_id
    )
    REFERENCES commerce_procurement.purchase_orders (
        organization_id, id
    )
);
"""

SQL += r"""
DO $block$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'supplier_profiles',
        'supplier_quotes',
        'purchase_orders',
        'purchase_order_lines',
        'goods_receipts',
        'goods_receipt_lines',
        'landed_expenses',
        'supplier_invoices',
        'supplier_payments',
        'purchase_returns',
        'supplier_credits',
        'procurement_commands'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE commerce_procurement.%I
             ENABLE ROW LEVEL SECURITY', t
        );

        EXECUTE format(
            'ALTER TABLE commerce_procurement.%I
             FORCE ROW LEVEL SECURITY', t
        );

        EXECUTE format(
            'CREATE POLICY procurement_owner_access
             ON commerce_procurement.%I
             FOR ALL TO perodeai_owner
             USING (TRUE) WITH CHECK (TRUE)', t
        );
    END LOOP;


    FOREACH t IN ARRAY ARRAY[
        'supplier_quotes',
        'purchase_order_lines',
        'goods_receipts',
        'goods_receipt_lines',
        'landed_expenses',
        'supplier_invoices',
        'supplier_payments',
        'purchase_returns',
        'supplier_credits'
    ]
    LOOP
        EXECUTE format(
            'CREATE TRIGGER procurement_history_immutable
             BEFORE UPDATE OR DELETE
             ON commerce_procurement.%I
             FOR EACH ROW
             EXECUTE FUNCTION
                commerce_sales.reject_mutation()', t
        );
    END LOOP;
END;
$block$;


REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_procurement

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;


GRANT USAGE ON SCHEMA commerce_procurement
TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("integrity", "0003_reconciliation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
