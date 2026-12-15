from django.db import migrations

SQL = r"""
INSERT INTO tenancy.role_permissions (
    role_code, permission_code
)
SELECT r.role_code, p.permission_code

FROM (
    VALUES ('owner'), ('admin'), ('manager'),
           ('staff'), ('analyst')
) AS r(role_code)

CROSS JOIN (
    VALUES
        ('procurement.read'),
        ('procurement.supplier'),
        ('procurement.quote'),
        ('procurement.write'),
        ('procurement.approve'),
        ('procurement.receive'),
        ('procurement.invoice'),
        ('procurement.payment'),
        ('procurement.return'),
        ('procurement.credit'),
        ('procurement.cost')
) AS p(permission_code)

WHERE r.role_code IN ('owner', 'admin')

   OR (
       r.role_code = 'manager'
       AND p.permission_code IN (
           'procurement.read',
           'procurement.supplier',
           'procurement.quote',
           'procurement.write',
           'procurement.receive',
           'procurement.return',
           'procurement.cost'
       )
   )

   OR (
       r.role_code = 'staff'
       AND p.permission_code IN (
           'procurement.read',
           'procurement.receive'
       )
   )

   OR (
       r.role_code = 'analyst'
       AND p.permission_code = 'procurement.read'
   )

ON CONFLICT DO NOTHING;


CREATE FUNCTION commerce_procurement.require_permission(
    p_actor UUID,
    p_session UUID,
    p_org UUID,
    p_permission TEXT,
    p_request UUID
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
BEGIN
    v_role := tenancy.require_customer_org_role(
        p_actor, p_session, p_org, p_request
    );

    IF NOT commerce_sales.role_has_permission(
        v_role, p_permission
    ) THEN
        RAISE EXCEPTION 'Procurement access denied'
            USING ERRCODE = '42501';
    END IF;

    RETURN v_role;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.number(
    p_value NUMERIC,
    p_scale INTEGER,
    p_positive BOOLEAN DEFAULT FALSE
)
RETURNS NUMERIC
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_value IS NULL
       OR p_value IN (
           'NaN'::NUMERIC,
           'Infinity'::NUMERIC,
           '-Infinity'::NUMERIC
       )
       OR p_value < 0
       OR p_value >= 1e18::NUMERIC
       OR p_value <> round(p_value, p_scale)
       OR (p_positive AND p_value = 0)
    THEN
        RAISE EXCEPTION 'Invalid procurement number'
            USING ERRCODE = '22023';
    END IF;

    RETURN round(p_value, p_scale);
END;
$function$;


CREATE FUNCTION commerce_procurement.required_text(
    p_value TEXT,
    p_max INTEGER
)
RETURNS TEXT
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_value IS NULL
       OR char_length(btrim(p_value))
            NOT BETWEEN 1 AND p_max
    THEN
        RAISE EXCEPTION 'Invalid procurement text'
            USING ERRCODE = '22023';
    END IF;

    RETURN btrim(p_value);
END;
$function$;


CREATE FUNCTION commerce_procurement.require_array(
    p_value JSONB,
    p_min INTEGER,
    p_max INTEGER
)
RETURNS VOID
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF jsonb_typeof(p_value)
        IS DISTINCT FROM 'array'
    THEN
        RAISE EXCEPTION 'Expected procurement array'
            USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_value)
        NOT BETWEEN p_min AND p_max
    THEN
        RAISE EXCEPTION 'Invalid procurement array size'
            USING ERRCODE = '22023';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE VIEW commerce_procurement.order_line_position
WITH (security_invoker = TRUE)
AS
SELECT
    l.*,

    COALESCE(r.received, 0) AS received_quantity,

    l.quantity - COALESCE(r.received, 0)
        AS unreceived_quantity

FROM commerce_procurement.purchase_order_lines AS l

LEFT JOIN LATERAL (
    SELECT SUM(quantity) AS received

    FROM commerce_procurement.goods_receipt_lines

    WHERE organization_id = l.organization_id
      AND purchase_order_line_id = l.id
) AS r ON TRUE;


CREATE VIEW commerce_procurement.receipt_position
WITH (security_invoker = TRUE)
AS
SELECT
    g.*,

    COALESCE(l.merchandise, 0)
        AS merchandise_total,

    COALESCE(l.landed, 0)
        AS landed_total,

    COALESCE(l.merchandise, 0)
        + COALESCE(l.landed, 0)
        AS inventory_total,

    COALESCE(l.merchandise, 0)
        + COALESCE(e.supplier_expenses, 0)
        AS invoice_expected

FROM commerce_procurement.goods_receipts AS g

LEFT JOIN LATERAL (
    SELECT
        SUM(merchandise_amount) AS merchandise,
        SUM(landed_expense) AS landed

    FROM commerce_procurement.goods_receipt_lines

    WHERE organization_id = g.organization_id
      AND receipt_id = g.id
) AS l ON TRUE

LEFT JOIN LATERAL (
    SELECT SUM(amount) AS supplier_expenses

    FROM commerce_procurement.landed_expenses

    WHERE organization_id = g.organization_id
      AND receipt_id = g.id
      AND charged_by_supplier
) AS e ON TRUE;


CREATE VIEW commerce_procurement.invoice_position
WITH (security_invoker = TRUE)
AS
SELECT
    i.*,

    COALESCE(p.paid, 0) AS paid_amount,

    COALESCE(c.credited, 0) AS credited_amount,

    i.amount - COALESCE(c.credited, 0)
        AS net_obligation,

    GREATEST(
        i.amount
        - COALESCE(c.credited, 0)
        - COALESCE(p.paid, 0),
        0
    ) AS outstanding_amount,

    GREATEST(
        COALESCE(p.paid, 0)
        + COALESCE(c.credited, 0)
        - i.amount,
        0
    ) AS supplier_recoverable,

    CASE
        WHEN COALESCE(p.paid, 0)
            + COALESCE(c.credited, 0) > i.amount
        THEN 'supplier_credit_due'

        WHEN COALESCE(p.paid, 0)
            + COALESCE(c.credited, 0) = i.amount
        THEN 'settled'

        WHEN COALESCE(p.paid, 0) = 0
        THEN 'unpaid'

        ELSE 'partially_paid'
    END AS payment_status

FROM commerce_procurement.supplier_invoices AS i

LEFT JOIN LATERAL (
    SELECT SUM(amount) AS paid

    FROM commerce_procurement.supplier_payments

    WHERE organization_id = i.organization_id
      AND invoice_id = i.id
) AS p ON TRUE

LEFT JOIN LATERAL (
    SELECT SUM(amount) AS credited

    FROM commerce_procurement.supplier_credits

    WHERE organization_id = i.organization_id
      AND invoice_id = i.id
) AS c ON TRUE;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.save_supplier_profile(
    p_org UUID,
    p_actor UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_supplier UUID :=
        (p_data ->> 'supplier_id')::UUID;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM commerce_catalog.suppliers
        WHERE organization_id = p_org
          AND id = v_supplier
    ) THEN
        RAISE EXCEPTION 'Supplier unavailable'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO commerce_procurement.supplier_profiles (
        organization_id,
        supplier_id,
        payment_term_days,
        expected_lead_days,
        purchasing_enabled,
        updated_by
    )
    VALUES (
        p_org,
        v_supplier,
        (p_data ->> 'payment_term_days')::INTEGER,
        (p_data ->> 'expected_lead_days')::INTEGER,
        (p_data ->> 'purchasing_enabled')::BOOLEAN,
        p_actor
    )
    ON CONFLICT (organization_id, supplier_id)
    DO UPDATE SET
        payment_term_days = EXCLUDED.payment_term_days,
        expected_lead_days = EXCLUDED.expected_lead_days,
        purchasing_enabled = EXCLUDED.purchasing_enabled,
        updated_by = EXCLUDED.updated_by,
        updated_at = clock_timestamp();

    RETURN v_supplier;
END;
$function$;


CREATE FUNCTION commerce_procurement.create_quote(
    p_org UUID,
    p_actor UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_quote UUID;
    v_currency TEXT;
    v_supplier UUID :=
        (p_data ->> 'supplier_id')::UUID;
    v_expiry DATE :=
        (p_data ->> 'valid_until')::DATE;
BEGIN
    SELECT base_currency INTO STRICT v_currency
    FROM tenancy.organizations
    WHERE id = p_org;

    IF NOT EXISTS (
        SELECT 1
        FROM commerce_procurement.supplier_profiles
        WHERE organization_id = p_org
          AND supplier_id = v_supplier
          AND purchasing_enabled
    ) THEN
        RAISE EXCEPTION 'Supplier purchasing disabled'
            USING ERRCODE = '23505';
    END IF;

    IF v_expiry IS NOT NULL
       AND v_expiry < CURRENT_DATE
    THEN
        RAISE EXCEPTION 'Quotation already expired'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO commerce_procurement.supplier_quotes (
        organization_id, supplier_id,
        variant_id, currency_code,
        unit_cost, minimum_quantity,
        valid_until, created_by
    )
    VALUES (
        p_org,
        v_supplier,
        (p_data ->> 'variant_id')::UUID,
        v_currency,

        commerce_procurement.number(
            (p_data ->> 'unit_cost')::NUMERIC, 4
        ),

        commerce_procurement.number(
            (p_data ->> 'minimum_quantity')::NUMERIC,
            6, TRUE
        ),

        v_expiry,
        p_actor
    )
    RETURNING id INTO v_quote;

    RETURN v_quote;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.create_order(
    p_org UUID,
    p_actor UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order UUID;
    v_branch UUID;
    v_currency TEXT;
    v_scale SMALLINT;

    v_supplier UUID :=
        (p_data ->> 'supplier_id')::UUID;

    v_warehouse UUID :=
        (p_data ->> 'warehouse_id')::UUID;

    v_expected DATE :=
        (p_data ->> 'expected_delivery_date')::DATE;

    v_profile
        commerce_procurement.supplier_profiles%ROWTYPE;

    v_quote
        commerce_procurement.supplier_quotes%ROWTYPE;

    v_variant RECORD;
    v_input JSONB;
    v_quote_id UUID;
    v_quantity NUMERIC;
    v_cost NUMERIC;

    v_line_number INTEGER := 0;
BEGIN
    PERFORM commerce_procurement.require_array(
        p_data -> 'lines', 1, 100
    );

    PERFORM commerce_inventory.require_warehouse(
        p_org, p_actor, v_warehouse
    );

    SELECT branch_id INTO STRICT v_branch
    FROM commerce_inventory.warehouses
    WHERE organization_id = p_org
      AND id = v_warehouse;

    SELECT base_currency INTO STRICT v_currency
    FROM tenancy.organizations
    WHERE id = p_org;

    v_scale := commerce_sales.currency_scale(v_currency);

    SELECT * INTO v_profile
    FROM commerce_procurement.supplier_profiles
    WHERE organization_id = p_org
      AND supplier_id = v_supplier;

    IF NOT FOUND OR NOT v_profile.purchasing_enabled THEN
        RAISE EXCEPTION 'Supplier unavailable'
            USING ERRCODE = '23505';
    END IF;

    IF v_expected IS NULL
       OR v_expected < CURRENT_DATE
    THEN
        RAISE EXCEPTION 'Invalid expected delivery date'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO commerce_procurement.purchase_orders (
        organization_id, supplier_id,
        branch_id, warehouse_id,
        currency_code, settlement_scale,
        payment_term_days, expected_delivery_date,
        created_by
    )
    VALUES (
        p_org, v_supplier, v_branch, v_warehouse,
        v_currency, v_scale,
        v_profile.payment_term_days, v_expected,
        p_actor
    )
    RETURNING id INTO v_order;


    FOR v_input IN
        SELECT value
        FROM jsonb_array_elements(p_data -> 'lines')
    LOOP
        v_line_number := v_line_number + 1;

        SELECT v.id, v.name, v.sku
        INTO v_variant

        FROM commerce_catalog.product_variants AS v

        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id

        WHERE v.organization_id = p_org
          AND v.id = (v_input ->> 'variant_id')::UUID
          AND v.status = 'active'
          AND p.status = 'active';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant unavailable'
                USING ERRCODE = '22023';
        END IF;

        v_quantity := commerce_procurement.number(
            (v_input ->> 'quantity')::NUMERIC,
            6, TRUE
        );

        v_cost := commerce_procurement.number(
            (v_input ->> 'unit_cost')::NUMERIC, 4
        );

        v_quote_id := (v_input ->> 'quote_id')::UUID;

        IF v_quote_id IS NOT NULL THEN

            SELECT * INTO v_quote
            FROM commerce_procurement.supplier_quotes
            WHERE organization_id = p_org
              AND id = v_quote_id;

            IF NOT FOUND
               OR v_quote.supplier_id <> v_supplier
               OR v_quote.variant_id <> v_variant.id
               OR v_quote.currency_code <> v_currency
               OR v_quote.unit_cost <> v_cost
               OR v_quantity < v_quote.minimum_quantity
               OR (
                   v_quote.valid_until IS NOT NULL
                   AND v_quote.valid_until < CURRENT_DATE
               )
            THEN
                RAISE EXCEPTION 'Invalid supplier quotation'
                    USING ERRCODE = '22023';
            END IF;

        END IF;

        INSERT INTO commerce_procurement.purchase_order_lines (
            organization_id, purchase_order_id,
            variant_id, quote_id, line_number,
            sku_snapshot, description_snapshot,
            quantity, unit_cost
        )
        VALUES (
            p_org, v_order, v_variant.id,
            v_quote_id, v_line_number,
            v_variant.sku, v_variant.name,
            v_quantity, v_cost
        );
    END LOOP;

    RETURN v_order;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.transition_order(
    p_org UUID,
    p_actor UUID,
    p_order UUID,
    p_action TEXT
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order commerce_procurement.purchase_orders%ROWTYPE;
    v_status TEXT;
BEGIN
    SELECT * INTO STRICT v_order

    FROM commerce_procurement.purchase_orders

    WHERE organization_id = p_org
      AND id = p_order

    FOR UPDATE;


    IF p_action IN ('order.approve', 'order.place') THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org, p_actor, v_order.warehouse_id
        );

        IF NOT EXISTS (
            SELECT 1
            FROM commerce_procurement.supplier_profiles
            WHERE organization_id = p_org
              AND supplier_id = v_order.supplier_id
              AND purchasing_enabled
        ) THEN
            RAISE EXCEPTION 'Supplier purchasing disabled'
                USING ERRCODE = '23505';
        END IF;

        IF EXISTS (
            SELECT 1

            FROM commerce_procurement.purchase_order_lines AS l

            JOIN commerce_procurement.supplier_quotes AS q
              ON q.organization_id = l.organization_id
             AND q.id = l.quote_id

            WHERE l.organization_id = p_org
              AND l.purchase_order_id = p_order
              AND q.valid_until < CURRENT_DATE
        ) THEN
            RAISE EXCEPTION 'Supplier quotation expired'
                USING ERRCODE = '23505';
        END IF;

    END IF;


    IF p_action = 'order.approve'
       AND v_order.status = 'draft'
    THEN

        v_status := 'approved';

        UPDATE commerce_procurement.purchase_orders

        SET status = v_status,
            approved_by = p_actor,
            approved_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = p_order;


    ELSIF p_action = 'order.place'
       AND v_order.status = 'approved'
    THEN

        v_status := 'ordered';

        UPDATE commerce_procurement.purchase_orders

        SET status = v_status,
            ordered_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = p_order;


    ELSIF p_action = 'order.cancel'
       AND v_order.status IN (
           'draft', 'approved', 'ordered'
       )
       AND NOT EXISTS (
           SELECT 1
           FROM commerce_procurement.goods_receipts
           WHERE organization_id = p_org
             AND purchase_order_id = p_order
       )
    THEN

        v_status := 'cancelled';

        UPDATE commerce_procurement.purchase_orders

        SET status = v_status,
            closed_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = p_order;


    ELSIF p_action = 'order.close_short'
       AND v_order.status = 'partially_received'
    THEN

        v_status := 'closed_short';

        UPDATE commerce_procurement.purchase_orders

        SET status = v_status,
            closed_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = p_order;


    ELSE

        RAISE EXCEPTION 'Invalid purchase order transition'
            USING ERRCODE = '23505';

    END IF;

    RETURN v_status;
END;
$function$;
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
        'correction.reverse',
        'purchase.receipt',
        'purchase.return'
    )
);
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.post_inventory(
    p_org UUID,
    p_actor UUID,
    p_request UUID,
    p_warehouse UUID,
    p_lot UUID,
    p_source UUID,
    p_quantity NUMERIC,
    p_value NUMERIC,
    p_action TEXT
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_operation UUID;
BEGIN
    IF p_action NOT IN (
        'purchase.receipt', 'purchase.return'
    ) OR p_action IS NULL
    THEN
        RAISE EXCEPTION 'Invalid procurement posting'
            USING ERRCODE = '22023';
    END IF;

    PERFORM commerce_inventory.require_warehouse(
        p_org, p_actor, p_warehouse
    );

    PERFORM commerce_inventory.validate_quantity(
        p_org, p_lot, p_quantity
    );

    PERFORM commerce_procurement.number(
        p_value, 6
    );

    IF p_action = 'purchase.receipt'
       AND NOT commerce_inventory.lot_is_eligible(
           p_org, p_lot
       )
    THEN
        RAISE EXCEPTION 'Inventory lot unavailable'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO commerce_inventory.inventory_operations (
        organization_id,
        actor_principal_id,
        request_id,
        idempotency_key,
        operation_type,
        request_payload,
        reason
    )
    VALUES (
        p_org,
        p_actor,
        p_request,
        gen_random_uuid(),
        p_action,

        jsonb_build_object(
            'source', 'procurement',
            'source_id', p_source,
            'warehouse_id', p_warehouse,
            'lot_id', p_lot,
            'quantity', p_quantity::TEXT
        ),

        CASE
            WHEN p_action = 'purchase.receipt'
            THEN 'Supplier goods receipt'
            ELSE 'Merchandise returned to supplier'
        END
    )
    RETURNING id INTO v_operation;


    PERFORM commerce_inventory.post_movement(
        p_org,
        v_operation,
        p_warehouse,
        p_lot,

        CASE
            WHEN p_action = 'purchase.receipt'
            THEN 'receipt'
            ELSE 'issue'
        END,

        CASE
            WHEN p_action = 'purchase.receipt'
            THEN p_quantity
            ELSE -p_quantity
        END,

        0,

        CASE
            WHEN p_action = 'purchase.receipt'
            THEN p_value
            ELSE -p_value
        END
    );


    UPDATE commerce_inventory.inventory_operations

    SET result_payload = jsonb_build_object(
        'source_id', p_source
    )

    WHERE organization_id = p_org
      AND id = v_operation;

    RETURN v_operation;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.receive_goods(
    p_org UUID,
    p_actor UUID,
    p_role TEXT,
    p_request UUID,
    p_order UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order commerce_procurement.purchase_orders%ROWTYPE;

    v_receipt UUID;
    v_receipt_line UUID;
    v_operation UUID;

    v_input JSONB;
    v_expense JSONB;
    v_prepared JSONB := '[]'::JSONB;

    v_seen UUID[] := ARRAY[]::UUID[];

    v_line
        commerce_procurement.order_line_position%ROWTYPE;

    v_lot UUID;
    v_variant UUID;

    v_quantity NUMERIC;
    v_merchandise NUMERIC;
    v_expense_amount NUMERIC;

    v_merchandise_total NUMERIC := 0;
    v_expense_total NUMERIC := 0;

    v_cumulative NUMERIC := 0;
    v_allocated NUMERIC := 0;
    v_next_allocation NUMERIC;
    v_line_allocation NUMERIC;

    v_previous_merchandise NUMERIC;
    v_value NUMERIC;
    v_scale SMALLINT;
BEGIN
    SELECT * INTO STRICT v_order

    FROM commerce_procurement.purchase_orders

    WHERE organization_id = p_org
      AND id = p_order

    FOR UPDATE;

    IF v_order.status NOT IN (
        'ordered', 'partially_received'
    ) THEN
        RAISE EXCEPTION 'Purchase order cannot receive goods'
            USING ERRCODE = '23505';
    END IF;

    PERFORM commerce_inventory.require_warehouse(
        p_org, p_actor, v_order.warehouse_id
    );

    v_scale := v_order.settlement_scale;

    PERFORM commerce_procurement.require_array(
        p_data -> 'lines', 1, 100
    );

    PERFORM commerce_procurement.require_array(
        COALESCE(p_data -> 'expenses', '[]'::JSONB),
        0, 30
    );


    FOR v_input IN

        SELECT value
        FROM jsonb_array_elements(p_data -> 'lines')

        ORDER BY value ->> 'purchase_order_line_id'

    LOOP

        SELECT * INTO v_line

        FROM commerce_procurement.order_line_position

        WHERE organization_id = p_org
          AND purchase_order_id = p_order
          AND id = (
              v_input ->> 'purchase_order_line_id'
          )::UUID;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Purchase order line unavailable'
                USING ERRCODE = '42501';
        END IF;

        IF v_line.id = ANY(v_seen) THEN
            RAISE EXCEPTION 'Duplicate receipt line'
                USING ERRCODE = '22023';
        END IF;

        v_seen := array_append(v_seen, v_line.id);

        v_lot := (v_input ->> 'lot_id')::UUID;

        v_quantity := commerce_procurement.number(
            (v_input ->> 'quantity')::NUMERIC,
            6, TRUE
        );

        IF v_quantity > v_line.unreceived_quantity THEN
            RAISE EXCEPTION 'Receipt exceeds ordered quantity'
                USING ERRCODE = '23505';
        END IF;

        SELECT i.variant_id INTO v_variant

        FROM commerce_inventory.inventory_lots AS l

        JOIN commerce_inventory.inventory_items AS i
          ON i.organization_id = l.organization_id
         AND i.id = l.item_id

        WHERE l.organization_id = p_org
          AND l.id = v_lot;

        IF NOT FOUND
           OR v_variant <> v_line.variant_id
        THEN
            RAISE EXCEPTION 'Receipt lot does not match variant'
                USING ERRCODE = '22023';
        END IF;


        PERFORM commerce_inventory.validate_quantity(
            p_org, v_lot, v_quantity
        );

        IF NOT commerce_inventory.lot_is_eligible(
            p_org, v_lot
        ) THEN
            RAISE EXCEPTION 'Receipt lot unavailable'
                USING ERRCODE = '22023';
        END IF;


        SELECT COALESCE(SUM(merchandise_amount), 0)
        INTO v_previous_merchandise

        FROM commerce_procurement.goods_receipt_lines

        WHERE organization_id = p_org
          AND purchase_order_line_id = v_line.id;


        v_merchandise := round(
            (
                v_line.received_quantity + v_quantity
            ) * v_line.unit_cost,
            v_scale
        ) - v_previous_merchandise;

        PERFORM commerce_sales.validate_amount(
            v_merchandise, v_scale
        );

        v_merchandise_total :=
            v_merchandise_total + v_merchandise;

        v_prepared := v_prepared || jsonb_build_array(
            jsonb_build_object(
                'line_id', v_line.id,
                'lot_id', v_lot,
                'quantity', v_quantity,
                'unit_cost', v_line.unit_cost,
                'merchandise', v_merchandise
            )
        );

    END LOOP;
"""

SQL += r"""

    FOR v_expense IN

        SELECT value

        FROM jsonb_array_elements(
            COALESCE(p_data -> 'expenses', '[]'::JSONB)
        )

    LOOP

        IF NOT commerce_sales.role_has_permission(
            p_role, 'procurement.cost'
        ) THEN
            RAISE EXCEPTION 'Landed cost authority denied'
                USING ERRCODE = '42501';
        END IF;

        v_expense_amount :=
            commerce_sales.validate_amount(
                (v_expense ->> 'amount')::NUMERIC,
                v_scale,
                FALSE
            );

        v_expense_total :=
            v_expense_total + v_expense_amount;

    END LOOP;

    IF v_expense_total > 0
       AND v_merchandise_total = 0
    THEN
        RAISE EXCEPTION
            'Cannot allocate expenses to zero-value merchandise'
            USING ERRCODE = '22023';
    END IF;


    INSERT INTO commerce_procurement.goods_receipts (
        organization_id,
        purchase_order_id,
        delivery_reference,
        received_by
    )
    VALUES (
        p_org,
        p_order,

        commerce_procurement.required_text(
            p_data ->> 'delivery_reference', 128
        ),

        p_actor
    )
    RETURNING id INTO v_receipt;


    FOR v_expense IN

        SELECT value

        FROM jsonb_array_elements(
            COALESCE(p_data -> 'expenses', '[]'::JSONB)
        )

    LOOP

        INSERT INTO commerce_procurement.landed_expenses (
            organization_id,
            receipt_id,
            expense_type,
            amount,
            charged_by_supplier,
            description
        )
        VALUES (
            p_org,
            v_receipt,
            v_expense ->> 'expense_type',
            (v_expense ->> 'amount')::NUMERIC,

            COALESCE(
                (v_expense ->> 'charged_by_supplier')::BOOLEAN,
                FALSE
            ),

            commerce_procurement.required_text(
                v_expense ->> 'description', 500
            )
        );

    END LOOP;


    FOR v_input IN

        SELECT value
        FROM jsonb_array_elements(v_prepared)

    LOOP

        v_merchandise :=
            (v_input ->> 'merchandise')::NUMERIC;

        v_cumulative :=
            v_cumulative + v_merchandise;

        v_next_allocation := CASE
            WHEN v_merchandise_total = 0
            THEN 0

            ELSE round(
                v_expense_total
                * v_cumulative
                / v_merchandise_total,
                v_scale
            )
        END;

        v_line_allocation :=
            v_next_allocation - v_allocated;

        v_allocated := v_next_allocation;

        v_value :=
            v_merchandise + v_line_allocation;

        v_receipt_line := gen_random_uuid();

        v_operation :=
            commerce_procurement.post_inventory(
                p_org,
                p_actor,
                p_request,
                v_order.warehouse_id,
                (v_input ->> 'lot_id')::UUID,
                v_receipt_line,
                (v_input ->> 'quantity')::NUMERIC,
                v_value,
                'purchase.receipt'
            );


        INSERT INTO commerce_procurement.goods_receipt_lines (
            id,
            organization_id,
            purchase_order_id,
            receipt_id,
            purchase_order_line_id,
            lot_id,
            quantity,
            unit_cost,
            merchandise_amount,
            landed_expense,
            inventory_operation_id
        )
        VALUES (
            v_receipt_line,
            p_org,
            p_order,
            v_receipt,
            (v_input ->> 'line_id')::UUID,
            (v_input ->> 'lot_id')::UUID,
            (v_input ->> 'quantity')::NUMERIC,
            (v_input ->> 'unit_cost')::NUMERIC,
            v_merchandise,
            v_line_allocation,
            v_operation
        );

    END LOOP;


    IF v_allocated <> v_expense_total THEN
        RAISE EXCEPTION 'Landed allocation mismatch'
            USING ERRCODE = '55000';
    END IF;


    IF EXISTS (
        SELECT 1
        FROM commerce_procurement.order_line_position
        WHERE organization_id = p_org
          AND purchase_order_id = p_order
          AND unreceived_quantity > 0
    ) THEN

        UPDATE commerce_procurement.purchase_orders

        SET status = 'partially_received'

        WHERE organization_id = p_org
          AND id = p_order;

    ELSE

        UPDATE commerce_procurement.purchase_orders

        SET status = 'received',
            closed_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = p_order;

    END IF;

    RETURN v_receipt;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.record_invoice(
    p_org UUID,
    p_actor UUID,
    p_order UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order commerce_procurement.purchase_orders%ROWTYPE;

    v_receipt
        commerce_procurement.receipt_position%ROWTYPE;

    v_invoice UUID;

    v_amount NUMERIC;

    v_date DATE :=
        (p_data ->> 'invoice_date')::DATE;
BEGIN
    SELECT * INTO STRICT v_order
    FROM commerce_procurement.purchase_orders
    WHERE organization_id = p_org
      AND id = p_order;

    SELECT * INTO v_receipt
    FROM commerce_procurement.receipt_position
    WHERE organization_id = p_org
      AND purchase_order_id = p_order
      AND id = (p_data ->> 'receipt_id')::UUID;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Goods receipt unavailable'
            USING ERRCODE = '42501';
    END IF;

    IF v_date IS NULL OR v_date > CURRENT_DATE THEN
        RAISE EXCEPTION 'Invalid invoice date'
            USING ERRCODE = '22023';
    END IF;

    v_amount := commerce_sales.validate_amount(
        (p_data ->> 'amount')::NUMERIC,
        v_order.settlement_scale
    );

    IF v_amount <> v_receipt.invoice_expected THEN
        RAISE EXCEPTION
            'Supplier invoice does not match goods receipt'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO commerce_procurement.supplier_invoices (
        organization_id,
        supplier_id,
        receipt_id,
        invoice_reference,
        invoice_date,
        due_date,
        currency_code,
        amount,
        created_by
    )
    VALUES (
        p_org,
        v_order.supplier_id,
        v_receipt.id,

        commerce_procurement.required_text(
            p_data ->> 'invoice_reference', 128
        ),

        v_date,
        v_date + v_order.payment_term_days,
        v_order.currency_code,
        v_amount,
        p_actor
    )
    RETURNING id INTO v_invoice;

    RETURN v_invoice;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.record_payment(
    p_org UUID,
    p_actor UUID,
    p_order UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_invoice UUID :=
        (p_data ->> 'invoice_id')::UUID;

    v_payment UUID;
    v_scale SMALLINT;
    v_amount NUMERIC;

    v_position
        commerce_procurement.invoice_position%ROWTYPE;
BEGIN
    SELECT i.id, o.settlement_scale
    INTO v_invoice, v_scale

    FROM commerce_procurement.supplier_invoices AS i

    JOIN commerce_procurement.goods_receipts AS g
      ON g.organization_id = i.organization_id
     AND g.id = i.receipt_id

    JOIN commerce_procurement.purchase_orders AS o
      ON o.organization_id = g.organization_id
     AND o.id = g.purchase_order_id

    WHERE i.organization_id = p_org
      AND i.id = (p_data ->> 'invoice_id')::UUID
      AND o.id = p_order

    FOR UPDATE OF i;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Supplier invoice unavailable'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO STRICT v_position
    FROM commerce_procurement.invoice_position
    WHERE organization_id = p_org
      AND id = v_invoice;

    v_amount := commerce_sales.validate_amount(
        (p_data ->> 'amount')::NUMERIC,
        v_scale, FALSE
    );

    IF v_amount > v_position.outstanding_amount THEN
        RAISE EXCEPTION 'Payment exceeds supplier liability'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO commerce_procurement.supplier_payments (
        organization_id,
        invoice_id,
        method,
        amount,
        external_reference,
        recorded_by
    )
    VALUES (
        p_org,
        v_invoice,
        p_data ->> 'method',
        v_amount,

        NULLIF(
            btrim(p_data ->> 'external_reference'),
            ''
        ),

        p_actor
    )
    RETURNING id INTO v_payment;

    RETURN v_payment;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.return_goods(
    p_org UUID,
    p_actor UUID,
    p_request UUID,
    p_order UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order commerce_procurement.purchase_orders%ROWTYPE;

    v_line
        commerce_procurement.goods_receipt_lines%ROWTYPE;

    v_return UUID := gen_random_uuid();
    v_operation UUID;

    v_quantity NUMERIC;
    v_previous_quantity NUMERIC;
    v_previous_credit NUMERIC;
    v_maximum_credit NUMERIC;

    v_inventory_value NUMERIC;
    v_reason TEXT;
BEGIN
    SELECT * INTO STRICT v_order

    FROM commerce_procurement.purchase_orders

    WHERE organization_id = p_org
      AND id = p_order;

    SELECT * INTO v_line

    FROM commerce_procurement.goods_receipt_lines

    WHERE organization_id = p_org
      AND purchase_order_id = p_order
      AND id = (
          p_data ->> 'receipt_line_id'
      )::UUID

    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Receipt line unavailable'
            USING ERRCODE = '42501';
    END IF;

    v_quantity := commerce_procurement.number(
        (p_data ->> 'quantity')::NUMERIC,
        6, TRUE
    );

    v_reason := commerce_procurement.required_text(
        p_data ->> 'reason', 1000
    );

    PERFORM commerce_inventory.validate_quantity(
        p_org, v_line.lot_id, v_quantity
    );

    SELECT
        COALESCE(SUM(quantity), 0),
        COALESCE(SUM(maximum_supplier_credit), 0)

    INTO
        v_previous_quantity,
        v_previous_credit

    FROM commerce_procurement.purchase_returns

    WHERE organization_id = p_org
      AND receipt_line_id = v_line.id;

    IF v_previous_quantity + v_quantity
        > v_line.quantity
    THEN
        RAISE EXCEPTION 'Return exceeds received quantity'
            USING ERRCODE = '23505';
    END IF;


    v_maximum_credit := round(
        v_line.merchandise_amount
        * (v_previous_quantity + v_quantity)
        / v_line.quantity,
        v_order.settlement_scale
    ) - v_previous_credit;


    v_inventory_value :=
        commerce_inventory.withdrawal_value(
            p_org,
            v_order.warehouse_id,
            v_line.lot_id,
            v_quantity
        );


    v_operation :=
        commerce_procurement.post_inventory(
            p_org,
            p_actor,
            p_request,
            v_order.warehouse_id,
            v_line.lot_id,
            v_return,
            v_quantity,
            v_inventory_value,
            'purchase.return'
        );


    INSERT INTO commerce_procurement.purchase_returns (
        id,
        organization_id,
        receipt_line_id,
        quantity,
        inventory_value_removed,
        maximum_supplier_credit,
        inventory_operation_id,
        reason,
        returned_by
    )
    VALUES (
        v_return,
        p_org,
        v_line.id,
        v_quantity,
        v_inventory_value,
        v_maximum_credit,
        v_operation,
        v_reason,
        p_actor
    );

    RETURN v_return;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.record_credit(
    p_org UUID,
    p_actor UUID,
    p_order UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_order commerce_procurement.purchase_orders%ROWTYPE;

    v_return commerce_procurement.purchase_returns%ROWTYPE;

    v_invoice
        commerce_procurement.invoice_position%ROWTYPE;

    v_invoice_id UUID :=
        (p_data ->> 'invoice_id')::UUID;

    v_return_id UUID :=
        (p_data ->> 'purchase_return_id')::UUID;

    v_receipt UUID;
    v_credit UUID;
    v_amount NUMERIC;
    v_previous NUMERIC;
BEGIN
    SELECT * INTO STRICT v_order

    FROM commerce_procurement.purchase_orders

    WHERE organization_id = p_org
      AND id = p_order;


    SELECT r.* INTO v_return

    FROM commerce_procurement.purchase_returns AS r

    JOIN commerce_procurement.goods_receipt_lines AS l
      ON l.organization_id = r.organization_id
     AND l.id = r.receipt_line_id

    WHERE r.organization_id = p_org
      AND r.id = v_return_id
      AND l.purchase_order_id = p_order;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Purchase return unavailable'
            USING ERRCODE = '42501';
    END IF;


    SELECT receipt_id INTO STRICT v_receipt

    FROM commerce_procurement.goods_receipt_lines

    WHERE organization_id = p_org
      AND id = v_return.receipt_line_id;


    SELECT * INTO v_invoice

    FROM commerce_procurement.invoice_position

    WHERE organization_id = p_org
      AND id = v_invoice_id
      AND supplier_id = v_order.supplier_id
      AND receipt_id = v_receipt;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Invoice and return do not match'
            USING ERRCODE = '42501';
    END IF;


    v_amount := commerce_sales.validate_amount(
        (p_data ->> 'amount')::NUMERIC,
        v_order.settlement_scale,
        FALSE
    );

    SELECT COALESCE(SUM(amount), 0)
    INTO v_previous

    FROM commerce_procurement.supplier_credits

    WHERE organization_id = p_org
      AND purchase_return_id = v_return_id;

    IF v_amount >
        v_return.maximum_supplier_credit - v_previous

       OR v_amount >
        v_invoice.amount - v_invoice.credited_amount

    THEN
        RAISE EXCEPTION 'Supplier credit exceeds entitlement'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO commerce_procurement.supplier_credits (
        organization_id,
        supplier_id,
        invoice_id,
        purchase_return_id,
        credit_reference,
        amount,
        recorded_by
    )
    VALUES (
        p_org,
        v_order.supplier_id,
        v_invoice_id,
        v_return_id,

        commerce_procurement.required_text(
            p_data ->> 'credit_reference', 128
        ),

        v_amount,
        p_actor
    )
    RETURNING id INTO v_credit;

    RETURN v_credit;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.customer_command(
    p_actor UUID,
    p_session UUID,
    p_org UUID,
    p_key UUID,
    p_action TEXT,
    p_data JSONB,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_role TEXT;
    v_permission TEXT;

    v_command UUID;
    v_order UUID;
    v_warehouse UUID;
    v_entity UUID;

    v_status TEXT;
    v_result JSONB;

    v_existing
        commerce_procurement.procurement_commands%ROWTYPE;
BEGIN
    IF p_key IS NULL
       OR jsonb_typeof(p_data)
            IS DISTINCT FROM 'object'
       OR octet_length(p_data::TEXT) > 131072
    THEN
        RAISE EXCEPTION 'Invalid procurement command'
            USING ERRCODE = '22023';
    END IF;


    v_permission := CASE p_action

        WHEN 'supplier.configure' THEN 'procurement.supplier'
        WHEN 'quote.create' THEN 'procurement.quote'

        WHEN 'order.create' THEN 'procurement.write'
        WHEN 'order.approve' THEN 'procurement.approve'
        WHEN 'order.place' THEN 'procurement.write'
        WHEN 'order.cancel' THEN 'procurement.approve'
        WHEN 'order.close_short' THEN 'procurement.approve'

        WHEN 'receipt.create' THEN 'procurement.receive'
        WHEN 'invoice.create' THEN 'procurement.invoice'
        WHEN 'payment.record' THEN 'procurement.payment'
        WHEN 'return.create' THEN 'procurement.return'
        WHEN 'credit.record' THEN 'procurement.credit'

        ELSE NULL
    END;

    IF v_permission IS NULL THEN
        RAISE EXCEPTION 'Unsupported procurement action'
            USING ERRCODE = '22023';
    END IF;


    v_role := commerce_procurement.require_permission(
        p_actor, p_session, p_org,
        v_permission, p_request
    );


    SELECT * INTO v_existing

    FROM commerce_procurement.procurement_commands

    WHERE organization_id = p_org
      AND actor_principal_id = p_actor
      AND idempotency_key = p_key

    FOR UPDATE;


    IF FOUND THEN

        IF v_existing.action <> p_action
           OR v_existing.request_payload
                IS DISTINCT FROM p_data
        THEN
            RAISE EXCEPTION 'Idempotency conflict'
                USING ERRCODE = '23505';
        END IF;

        IF v_existing.purchase_order_id IS NOT NULL THEN

            SELECT warehouse_id INTO STRICT v_warehouse

            FROM commerce_procurement.purchase_orders

            WHERE organization_id = p_org
              AND id = v_existing.purchase_order_id;

            PERFORM commerce_inventory.require_warehouse(
                p_org, p_actor, v_warehouse, FALSE
            );

        END IF;

        IF v_existing.result_payload IS NULL THEN
            RAISE EXCEPTION 'Incomplete procurement command'
                USING ERRCODE = '55000';
        END IF;

        IF p_action = 'receipt.create'
           AND jsonb_array_length(
               COALESCE(
                   p_data -> 'expenses', '[]'::JSONB
               )
           ) > 0
           AND NOT commerce_sales.role_has_permission(
               v_role, 'procurement.cost'
           )
        THEN
            RAISE EXCEPTION 'Landed cost authority denied'
                USING ERRCODE = '42501';
        END IF;

        RETURN v_existing.result_payload
            || jsonb_build_object('replayed', TRUE);

    END IF;


    IF p_action = 'order.create' THEN

        v_warehouse :=
            (p_data ->> 'warehouse_id')::UUID;

        PERFORM commerce_inventory.require_warehouse(
            p_org, p_actor, v_warehouse
        );


    ELSIF p_action NOT IN (
        'supplier.configure', 'quote.create'
    ) THEN

        v_order :=
            (p_data ->> 'purchase_order_id')::UUID;

        SELECT warehouse_id INTO v_warehouse

        FROM commerce_procurement.purchase_orders

        WHERE organization_id = p_org
          AND id = v_order

        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Purchase order unavailable'
                USING ERRCODE = '42501';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org, p_actor, v_warehouse, FALSE
        );

    END IF;


    INSERT INTO commerce_procurement.procurement_commands (
        organization_id,
        actor_principal_id,
        request_id,
        idempotency_key,
        action,
        purchase_order_id,
        request_payload
    )
    VALUES (
        p_org,
        p_actor,
        p_request,
        p_key,
        p_action,
        v_order,
        p_data
    )
    RETURNING id INTO v_command;


    CASE p_action
"""

SQL += r"""

    WHEN 'supplier.configure' THEN

        v_entity :=
            commerce_procurement.save_supplier_profile(
                p_org, p_actor, p_data
            );

        v_result := jsonb_build_object(
            'supplier_id', v_entity
        );


    WHEN 'quote.create' THEN

        v_entity :=
            commerce_procurement.create_quote(
                p_org, p_actor, p_data
            );

        v_result := jsonb_build_object(
            'quote_id', v_entity
        );


    WHEN 'order.create' THEN

        v_order :=
            commerce_procurement.create_order(
                p_org, p_actor, p_data
            );

        v_result := jsonb_build_object(
            'status', 'draft'
        );


    WHEN 'order.approve',
         'order.place',
         'order.cancel',
         'order.close_short'
    THEN

        v_status :=
            commerce_procurement.transition_order(
                p_org, p_actor, v_order, p_action
            );

        v_result := jsonb_build_object(
            'status', v_status
        );


    WHEN 'receipt.create' THEN

        v_entity :=
            commerce_procurement.receive_goods(
                p_org, p_actor, v_role,
                p_request, v_order, p_data
            );

        v_result := jsonb_build_object(
            'receipt_id', v_entity
        );


    WHEN 'invoice.create' THEN

        v_entity :=
            commerce_procurement.record_invoice(
                p_org, p_actor, v_order, p_data
            );

        v_result := jsonb_build_object(
            'invoice_id', v_entity
        );


    WHEN 'payment.record' THEN

        v_entity :=
            commerce_procurement.record_payment(
                p_org, p_actor, v_order, p_data
            );

        v_result := jsonb_build_object(
            'payment_id', v_entity
        );


    WHEN 'return.create' THEN

        v_entity :=
            commerce_procurement.return_goods(
                p_org, p_actor,
                p_request, v_order, p_data
            );

        v_result := jsonb_build_object(
            'return_id', v_entity
        );


    WHEN 'credit.record' THEN

        v_entity :=
            commerce_procurement.record_credit(
                p_org, p_actor, v_order, p_data
            );

        v_result := jsonb_build_object(
            'credit_id', v_entity
        );

    END CASE;


    IF v_order IS NOT NULL THEN
        v_result := v_result || jsonb_build_object(
            'purchase_order_id', v_order
        );
    END IF;

    v_result := v_result || jsonb_build_object(
        'command_id', v_command,
        'replayed', FALSE
    );

    UPDATE commerce_procurement.procurement_commands

    SET purchase_order_id = v_order,
        result_payload = v_result

    WHERE organization_id = p_org
      AND id = v_command;

    RETURN v_result;
END;
$function$;
"""

SQL += r"""
ALTER TABLE operations.commercial_outbox

DROP CONSTRAINT commercial_outbox_source_domain_check;

ALTER TABLE operations.commercial_outbox

ADD CONSTRAINT commercial_outbox_source_domain_check

CHECK (
    source_domain IN (
        'catalogue',
        'inventory',
        'sales',
        'procurement'
    )
);


CREATE FUNCTION commerce_procurement.emit_event()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF OLD.result_payload IS NULL
       AND NEW.result_payload IS NOT NULL
    THEN

        INSERT INTO operations.commercial_outbox (
            organization_id,
            source_domain,
            source_id,
            event_type
        )
        VALUES (
            NEW.organization_id,
            'procurement',
            NEW.id::TEXT,
            NEW.action
        );

    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER procurement_commercial_outbox

AFTER UPDATE OF result_payload

ON commerce_procurement.procurement_commands

FOR EACH ROW

EXECUTE FUNCTION commerce_procurement.emit_event();
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.guard_command()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Procurement history is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.result_payload IS NOT NULL

       OR NEW.result_payload IS NULL

       OR (
           to_jsonb(NEW)
               - ARRAY['result_payload', 'purchase_order_id']
       )
       IS DISTINCT FROM (
           to_jsonb(OLD)
               - ARRAY['result_payload', 'purchase_order_id']
       )

       OR (
           OLD.purchase_order_id IS NOT NULL
           AND NEW.purchase_order_id
                IS DISTINCT FROM OLD.purchase_order_id
       )
    THEN
        RAISE EXCEPTION 'Procurement history is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER procurement_command_guard
BEFORE UPDATE OR DELETE
ON commerce_procurement.procurement_commands

FOR EACH ROW

EXECUTE FUNCTION commerce_procurement.guard_command();


CREATE FUNCTION commerce_procurement.guard_order()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Purchase orders cannot be deleted'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.status IN (
        'received', 'cancelled', 'closed_short'
    ) THEN
        RAISE EXCEPTION 'Finalized purchase order'
            USING ERRCODE = '55000';
    END IF;

    IF (
        to_jsonb(NEW) - ARRAY[
            'status', 'approved_by', 'approved_at',
            'ordered_at', 'closed_at'
        ]
    ) IS DISTINCT FROM (
        to_jsonb(OLD) - ARRAY[
            'status', 'approved_by', 'approved_at',
            'ordered_at', 'closed_at'
        ]
    ) THEN
        RAISE EXCEPTION 'Purchase commitment is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF NOT (
        (OLD.status = 'draft'
            AND NEW.status IN ('approved', 'cancelled'))

        OR (OLD.status = 'approved'
            AND NEW.status IN ('ordered', 'cancelled'))

        OR (OLD.status = 'ordered'
            AND NEW.status IN (
                'partially_received', 'received', 'cancelled'
            ))

        OR (OLD.status = 'partially_received'
            AND NEW.status IN (
                'partially_received', 'received', 'closed_short'
            ))
    ) THEN
        RAISE EXCEPTION 'Invalid purchase order transition'
            USING ERRCODE = '23505';
    END IF;

    IF OLD.approved_at IS NOT NULL AND (
        NEW.approved_at IS DISTINCT FROM OLD.approved_at
        OR NEW.approved_by IS DISTINCT FROM OLD.approved_by
    ) THEN
        RAISE EXCEPTION 'Approval history is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.ordered_at IS NOT NULL
       AND NEW.ordered_at IS DISTINCT FROM OLD.ordered_at
    THEN
        RAISE EXCEPTION 'Order history is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER procurement_order_guard
BEFORE UPDATE OR DELETE
ON commerce_procurement.purchase_orders

FOR EACH ROW

EXECUTE FUNCTION commerce_procurement.guard_order();
"""

SQL += r"""
CREATE FUNCTION commerce_procurement.guard_order_line_insert()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF NOT EXISTS (
        SELECT 1

        FROM commerce_procurement.purchase_orders

        WHERE organization_id = NEW.organization_id
          AND id = NEW.purchase_order_id
          AND status = 'draft'
    ) THEN
        RAISE EXCEPTION
            'Approved purchase lines are immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER procurement_order_line_insert_guard

BEFORE INSERT
ON commerce_procurement.purchase_order_lines

FOR EACH ROW

EXECUTE FUNCTION
    commerce_procurement.guard_order_line_insert();
"""

SQL += r"""
REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_procurement

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;


GRANT EXECUTE ON FUNCTION
    commerce_procurement.customer_command(
        UUID, UUID, UUID, UUID, TEXT, JSONB, UUID
    )

TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("procurement", "0001_procurement_foundation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
