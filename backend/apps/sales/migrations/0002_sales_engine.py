from django.db import migrations

SQL = r"""
INSERT INTO tenancy.role_permissions (
    role_code, permission_code
)
SELECT role_code, permission_code

FROM (
    VALUES
        ('owner', 'sales.read'),
        ('admin', 'sales.read'),
        ('manager', 'sales.read'),
        ('staff', 'sales.read'),
        ('analyst', 'sales.read'),

        ('owner', 'sales.write'),
        ('admin', 'sales.write'),
        ('manager', 'sales.write'),
        ('staff', 'sales.write'),

        ('owner', 'sales.discount'),
        ('admin', 'sales.discount'),
        ('manager', 'sales.discount'),

        ('owner', 'sales.payment'),
        ('admin', 'sales.payment'),
        ('manager', 'sales.payment'),
        ('staff', 'sales.payment'),

        ('owner', 'sales.return'),
        ('admin', 'sales.return'),
        ('manager', 'sales.return'),

        ('owner', 'sales.refund'),
        ('admin', 'sales.refund'),

        ('owner', 'sales.cost'),
        ('admin', 'sales.cost'),

        ('owner', 'sales.customer'),
        ('admin', 'sales.customer'),
        ('manager', 'sales.customer'),
        ('staff', 'sales.customer'),

        ('owner', 'sales.audit'),
        ('admin', 'sales.audit')

) AS permissions(role_code, permission_code)

ON CONFLICT DO NOTHING;


GRANT USAGE ON SCHEMA commerce_sales
TO perodeai_app;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.role_has_permission(
    p_role TEXT,
    p_permission TEXT
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT EXISTS (
        SELECT 1
        FROM tenancy.role_permissions
        WHERE role_code = p_role
          AND permission_code = p_permission
    );
$function$;


CREATE FUNCTION commerce_sales.require_permission(
    p_actor UUID,
    p_session_version UUID,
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
        p_actor,
        p_session_version,
        p_org,
        p_request
    );

    IF NOT commerce_sales.role_has_permission(
        v_role, p_permission
    ) THEN
        RAISE EXCEPTION 'Sales access denied'
            USING ERRCODE = '42501';
    END IF;

    RETURN v_role;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.currency_scale(
    p_currency TEXT
)
RETURNS SMALLINT
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_currency IN ('UGX', 'RWF', 'BIF') THEN
        RETURN 0;
    END IF;

    IF p_currency IN (
        'TZS', 'USD', 'KES',
        'ZMW', 'MWK', 'CDF'
    ) THEN
        RETURN 2;
    END IF;

    RAISE EXCEPTION 'Unsupported sale currency'
        USING ERRCODE = '22023';
END;
$function$;


CREATE FUNCTION commerce_sales.validate_amount(
    p_amount NUMERIC,
    p_scale SMALLINT,
    p_allow_zero BOOLEAN DEFAULT TRUE
)
RETURNS NUMERIC
LANGUAGE plpgsql
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_amount IS NULL
       OR p_amount IN (
           'NaN'::NUMERIC,
           'Infinity'::NUMERIC,
           '-Infinity'::NUMERIC
       )
       OR p_amount < 0
       OR p_amount >= 1e26::NUMERIC
       OR (
           NOT p_allow_zero
           AND p_amount = 0
       )
       OR p_scale IS NULL
       OR p_scale NOT IN (0, 2)
    THEN
        RAISE EXCEPTION 'Invalid commercial amount'
            USING ERRCODE = '22023';
    END IF;

    IF p_amount <> round(p_amount, p_scale) THEN
        RAISE EXCEPTION 'Invalid settlement precision'
            USING ERRCODE = '22023';
    END IF;

    RETURN round(p_amount, p_scale);
END;
$function$;
"""

SQL += r"""
CREATE VIEW commerce_sales.sale_summary
WITH (security_invoker = TRUE)
AS
SELECT
    s.*,

    COALESCE(r.credit_total, 0)
        AS return_credit,

    COALESCE(p.paid, 0)
        AS total_paid,

    COALESCE(p.refunded, 0)
        AS total_refunded,

    s.net_amount
        - COALESCE(r.credit_total, 0)
        AS net_revenue,

    COALESCE(p.paid, 0)
        - COALESCE(p.refunded, 0)
        AS net_received,

    CASE
        WHEN s.status = 'completed'
        THEN COALESCE(c.cogs, 0)
        ELSE NULL
    END AS original_cogs,

    COALESCE(r.cogs_reversed, 0)
        AS reversed_cogs,

    COALESCE(rs.all_returned, FALSE)
        AS all_returned,

    COALESCE(rs.any_returned, FALSE)
        AS any_returned

FROM commerce_sales.sales AS s

LEFT JOIN LATERAL (
    SELECT
        SUM(credit_amount) AS credit_total,
        SUM(cogs_reversed) AS cogs_reversed

    FROM commerce_sales.sale_returns AS r

    WHERE r.organization_id = s.organization_id
      AND r.sale_id = s.id
) AS r ON TRUE

LEFT JOIN LATERAL (
    SELECT
        SUM(amount) FILTER (
            WHERE entry_type = 'payment'
        ) AS paid,

        SUM(amount) FILTER (
            WHERE entry_type = 'refund'
        ) AS refunded

    FROM commerce_sales.payment_entries AS p

    WHERE p.organization_id = s.organization_id
      AND p.sale_id = s.id
) AS p ON TRUE

LEFT JOIN LATERAL (
    SELECT SUM(cogs) AS cogs

    FROM commerce_sales.sale_lines AS l

    WHERE l.organization_id = s.organization_id
      AND l.sale_id = s.id
) AS c ON TRUE

LEFT JOIN LATERAL (
    SELECT
        bool_and(
            COALESCE(q.quantity, 0) = l.quantity
        ) AS all_returned,

        bool_or(
            COALESCE(q.quantity, 0) > 0
        ) AS any_returned

    FROM commerce_sales.sale_lines AS l

    LEFT JOIN LATERAL (
        SELECT SUM(quantity) AS quantity

        FROM commerce_sales.sale_returns AS sr

        WHERE sr.organization_id = l.organization_id
          AND sr.sale_id = l.sale_id
          AND sr.sale_line_id = l.id
    ) AS q ON TRUE

    WHERE l.organization_id = s.organization_id
      AND l.sale_id = s.id
) AS rs ON TRUE;


CREATE VIEW commerce_sales.sale_position
WITH (security_invoker = TRUE)
AS
SELECT
    x.*,

    CASE
        WHEN x.status = 'completed'
        THEN GREATEST(
            x.net_revenue - x.net_received,
            0
        )
        ELSE 0
    END AS outstanding_amount,

    CASE
        WHEN x.status = 'completed'
        THEN GREATEST(
            x.net_received - x.net_revenue,
            0
        )
        ELSE 0
    END AS refund_due,

    CASE
        WHEN x.status <> 'completed'
        THEN 'not_due'

        WHEN x.net_received > x.net_revenue
        THEN 'refund_due'

        WHEN x.net_received = x.net_revenue
        THEN 'paid'

        WHEN x.net_received = 0
        THEN 'unpaid'

        ELSE 'partially_paid'
    END AS payment_status,

    CASE
        WHEN x.all_returned THEN 'full'
        WHEN x.any_returned THEN 'partial'
        ELSE 'none'
    END AS return_status,

    CASE
        WHEN x.status = 'completed'
         AND x.all_returned
         AND x.total_paid > 0
         AND x.total_paid = x.total_refunded
        THEN 'refunded'
        ELSE x.status
    END AS commercial_status,

    CASE
        WHEN x.status = 'completed'
        THEN x.original_cogs - x.reversed_cogs
        ELSE NULL
    END AS net_cogs,

    CASE
        WHEN x.status = 'completed'
        THEN x.net_revenue
             - x.original_cogs
             + x.reversed_cogs
        ELSE NULL
    END AS gross_profit

FROM commerce_sales.sale_summary AS x;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.post_inventory(
    p_org UUID,
    p_actor UUID,
    p_role TEXT,
    p_request UUID,
    p_sale UUID,
    p_line UUID,
    p_warehouse UUID,
    p_lot UUID,
    p_quantity NUMERIC,
    p_reservation UUID,
    p_action TEXT,
    p_return_cost NUMERIC DEFAULT NULL
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_operation UUID;

    v_reservation
        commerce_inventory.reservations%ROWTYPE;

    v_value NUMERIC;
    v_movement TEXT;
    v_operation_type TEXT;

    v_quantity_delta NUMERIC;
    v_reserved_delta NUMERIC := 0;
    v_value_delta NUMERIC;
BEGIN
    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        p_warehouse
    );

    PERFORM commerce_inventory.validate_quantity(
        p_org,
        p_lot,
        p_quantity
    );

    IF NOT commerce_inventory.lot_is_eligible(
        p_org,
        p_lot
    ) THEN
        RAISE EXCEPTION 'Merchandise is not eligible'
            USING ERRCODE = '22023';
    END IF;


    IF p_action = 'checkout' THEN

        IF p_reservation IS NOT NULL THEN

            SELECT *
            INTO v_reservation

            FROM commerce_inventory.reservations

            WHERE organization_id = p_org
              AND id = p_reservation

            FOR UPDATE;

            IF NOT FOUND
               OR v_reservation.status <> 'active'
               OR v_reservation.warehouse_id
                   <> p_warehouse
               OR v_reservation.lot_id <> p_lot
               OR v_reservation.quantity
                   <> p_quantity
               OR v_reservation.expires_at
                   <= clock_timestamp()
            THEN
                RAISE EXCEPTION
                    'Reservation is not consumable'
                    USING ERRCODE = '23505';
            END IF;

            IF v_reservation.created_by <> p_actor
               AND p_role NOT IN (
                   'owner', 'admin', 'manager'
               )
            THEN
                RAISE EXCEPTION
                    'Reservation access denied'
                    USING ERRCODE = '42501';
            END IF;

            v_value :=
                commerce_inventory.withdrawal_value(
                    p_org,
                    p_warehouse,
                    p_lot,
                    p_quantity,
                    TRUE
                );

            v_operation_type := 'sale.consume';
            v_movement := 'consume';
            v_reserved_delta := -p_quantity;

        ELSE

            v_value :=
                commerce_inventory.withdrawal_value(
                    p_org,
                    p_warehouse,
                    p_lot,
                    p_quantity
                );

            v_operation_type := 'sale.issue';
            v_movement := 'issue';

        END IF;

        v_quantity_delta := -p_quantity;
        v_value_delta := -v_value;


    ELSIF p_action = 'return' THEN

        IF p_return_cost IS NULL
           OR p_return_cost < 0
           OR p_return_cost IN (
               'NaN'::NUMERIC,
               'Infinity'::NUMERIC,
               '-Infinity'::NUMERIC
           )
           OR p_return_cost
              <> round(p_return_cost, 6)
           OR p_reservation IS NOT NULL
        THEN
            RAISE EXCEPTION 'Invalid return valuation'
                USING ERRCODE = '22023';
        END IF;

        v_operation_type := 'sale.return';
        v_movement := 'receipt';

        v_quantity_delta := p_quantity;
        v_value_delta := p_return_cost;

    ELSE

        RAISE EXCEPTION 'Invalid sales stock action'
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
        v_operation_type,

        jsonb_build_object(
            'source', 'sales',
            'sale_id', p_sale,
            'sale_line_id', p_line,
            'warehouse_id', p_warehouse,
            'lot_id', p_lot,
            'quantity', p_quantity::TEXT
        ),

        CASE
            WHEN p_action = 'checkout'
            THEN 'Sales checkout'
            ELSE 'Restockable sales return'
        END
    )
    RETURNING id INTO v_operation;


    PERFORM commerce_inventory.post_movement(
        p_org,
        v_operation,
        p_warehouse,
        p_lot,
        v_movement,
        v_quantity_delta,
        v_reserved_delta,
        v_value_delta
    );


    IF p_action = 'checkout'
       AND p_reservation IS NOT NULL
    THEN

        UPDATE commerce_inventory.reservations

        SET
            status = 'consumed',
            resolved_at = clock_timestamp(),
            resolved_operation_id = v_operation

        WHERE organization_id = p_org
          AND id = p_reservation;

    END IF;


    UPDATE commerce_inventory.inventory_operations

    SET result_payload = jsonb_build_object(
        'sale_id', p_sale,
        'sale_line_id', p_line
    )

    WHERE organization_id = p_org
      AND id = v_operation;

    RETURN v_operation;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.create_draft(
    p_org UUID,
    p_actor UUID,
    p_role TEXT,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_sale UUID;
    v_warehouse UUID;
    v_branch UUID;
    v_lot UUID;

    v_currency TEXT;
    v_scale SMALLINT;

    v_input JSONB;
    v_product RECORD;

    v_line_number INTEGER := 0;

    v_quantity NUMERIC;
    v_gross NUMERIC;
    v_discount NUMERIC;
    v_transaction_discount NUMERIC;

    v_total NUMERIC;
    v_line_discounts NUMERIC;
    v_discount_base NUMERIC;
BEGIN
    IF jsonb_typeof(p_data -> 'lines')
        IS DISTINCT FROM 'array'
    THEN
        RAISE EXCEPTION 'Sale lines required'
            USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_data -> 'lines')
        NOT BETWEEN 1 AND 100
    THEN
        RAISE EXCEPTION 'Invalid number of sale lines'
            USING ERRCODE = '22023';
    END IF;


    v_warehouse :=
        (p_data ->> 'warehouse_id')::UUID;

    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        v_warehouse
    );

    SELECT branch_id
    INTO STRICT v_branch
    FROM commerce_inventory.warehouses
    WHERE organization_id = p_org
      AND id = v_warehouse;

    SELECT base_currency
    INTO STRICT v_currency
    FROM tenancy.organizations
    WHERE id = p_org;

    v_scale :=
        commerce_sales.currency_scale(v_currency);


    v_transaction_discount :=
        commerce_sales.validate_amount(
            COALESCE(
                (p_data ->> 'transaction_discount')::NUMERIC,
                0
            ),
            v_scale
        );

    IF v_transaction_discount > 0
       AND NOT commerce_sales.role_has_permission(
           p_role, 'sales.discount'
       )
    THEN
        RAISE EXCEPTION 'Discount authority denied'
            USING ERRCODE = '42501';
    END IF;


    INSERT INTO commerce_sales.sales (
        organization_id,
        branch_id,
        warehouse_id,
        customer_id,
        created_by,
        currency_code,
        settlement_scale
    )
    VALUES (
        p_org,
        v_branch,
        v_warehouse,
        (p_data ->> 'customer_id')::UUID,
        p_actor,
        v_currency,
        v_scale
    )
    RETURNING id INTO v_sale;


    FOR v_input IN

        SELECT value
        FROM jsonb_array_elements(
            p_data -> 'lines'
        )

    LOOP

        v_line_number := v_line_number + 1;

        IF jsonb_typeof(v_input) <> 'object' THEN
            RAISE EXCEPTION 'Invalid sale line'
                USING ERRCODE = '22023';
        END IF;

        v_lot :=
            (v_input ->> 'lot_id')::UUID;

        v_quantity :=
            (v_input ->> 'quantity')::NUMERIC;

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        IF NOT commerce_inventory.lot_is_eligible(
            p_org,
            v_lot
        ) THEN
            RAISE EXCEPTION 'Merchandise unavailable'
                USING ERRCODE = '22023';
        END IF;


        SELECT
            v.id AS variant_id,
            v.name AS variant_name,
            v.sku,
            v.unit_code,

            p.name AS product_name,

            vp.revision,
            vp.selling_price,
            vp.currency_code

        INTO v_product

        FROM commerce_inventory.inventory_lots AS l

        JOIN commerce_inventory.inventory_items AS i
          ON i.organization_id = l.organization_id
         AND i.id = l.item_id

        JOIN commerce_catalog.product_variants AS v
          ON v.organization_id = i.organization_id
         AND v.id = i.variant_id

        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id

        JOIN LATERAL (
            SELECT
                revision,
                selling_price,
                currency_code

            FROM commerce_catalog.variant_prices

            WHERE organization_id = v.organization_id
              AND variant_id = v.id

            ORDER BY revision DESC
            LIMIT 1
        ) AS vp ON TRUE

        WHERE l.organization_id = p_org
          AND l.id = v_lot;


        IF NOT FOUND
           OR v_product.currency_code <> v_currency
        THEN
            RAISE EXCEPTION 'Sale price unavailable'
                USING ERRCODE = '22023';
        END IF;


        v_gross :=
            commerce_sales.validate_amount(
                round(
                    v_quantity
                    * v_product.selling_price,
                    v_scale
                ),
                v_scale
            );

        v_discount :=
            commerce_sales.validate_amount(
                COALESCE(
                    (v_input ->> 'line_discount')::NUMERIC,
                    0
                ),
                v_scale
            );

        IF v_discount > v_gross THEN
            RAISE EXCEPTION 'Line discount exceeds value'
                USING ERRCODE = '22023';
        END IF;

        IF v_discount > 0
           AND NOT commerce_sales.role_has_permission(
               p_role,
               'sales.discount'
           )
        THEN
            RAISE EXCEPTION 'Discount authority denied'
                USING ERRCODE = '42501';
        END IF;

        IF v_input ->> 'reservation_id' IS NOT NULL THEN

            IF NOT EXISTS (
                SELECT 1

                FROM commerce_inventory.reservations AS r

                WHERE r.organization_id = p_org

                AND r.id =
                    (v_input ->> 'reservation_id')::UUID

                AND r.warehouse_id = v_warehouse
                AND r.lot_id = v_lot
                AND r.quantity = v_quantity                    AND r.status = 'active'
                AND r.expires_at > clock_timestamp()

                AND (
                    r.created_by = p_actor

                    OR p_role IN (
                        'owner', 'admin', 'manager'
                    )
                )
            ) THEN
                RAISE EXCEPTION 'Reservation unavailable'
                    USING ERRCODE = '22023';
            END IF;
        END IF;

        INSERT INTO commerce_sales.sale_lines (
            organization_id,
            sale_id,
            line_number,
            variant_id,
            lot_id,
            reservation_id,
            product_name,
            variant_name,
            sku,
            unit_code,
            price_revision,
            quantity,
            unit_price,
            gross_amount,
            line_discount
        )
        VALUES (
            p_org,
            v_sale,
            v_line_number,
            v_product.variant_id,
            v_lot,
            (v_input ->> 'reservation_id')::UUID,
            v_product.product_name,
            v_product.variant_name,
            v_product.sku,
            v_product.unit_code,
            v_product.revision,
            v_quantity,
            v_product.selling_price,
            v_gross,
            v_discount
        );

    END LOOP;


    SELECT
        SUM(gross_amount),
        SUM(line_discount)

    INTO
        v_total,
        v_line_discounts

    FROM commerce_sales.sale_lines

    WHERE organization_id = p_org
      AND sale_id = v_sale;

    v_discount_base :=
        v_total - v_line_discounts;

    IF v_transaction_discount > v_discount_base THEN
        RAISE EXCEPTION
            'Transaction discount exceeds sale value'
            USING ERRCODE = '22023';
    END IF;


    IF v_discount_base > 0
       AND v_transaction_discount > 0
    THEN

        WITH allocation AS (
            SELECT
                id,

                gross_amount - line_discount
                    AS line_base,

                SUM(
                    gross_amount - line_discount
                ) OVER (
                    ORDER BY line_number
                    ROWS BETWEEN UNBOUNDED PRECEDING
                        AND CURRENT ROW
                ) AS cumulative_base

            FROM commerce_sales.sale_lines

            WHERE organization_id = p_org
              AND sale_id = v_sale
        )

        UPDATE commerce_sales.sale_lines AS l

        SET allocated_discount =
            round(
                v_transaction_discount
                * a.cumulative_base
                / v_discount_base,
                v_scale
            )
            -
            round(
                v_transaction_discount
                * (
                    a.cumulative_base
                    - a.line_base
                )
                / v_discount_base,
                v_scale
            )

        FROM allocation AS a

        WHERE l.organization_id = p_org
          AND l.sale_id = v_sale
          AND l.id = a.id;

    END IF;


    UPDATE commerce_sales.sales

    SET
        gross_amount = v_total,
        line_discount_total = v_line_discounts,
        transaction_discount =
            v_transaction_discount

    WHERE organization_id = p_org
      AND id = v_sale;

    RETURN v_sale;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.confirm_sale(
    p_org UUID,
    p_actor UUID,
    p_sale UUID
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_sale commerce_sales.sales%ROWTYPE;
BEGIN
    SELECT *
    INTO STRICT v_sale

    FROM commerce_sales.sales

    WHERE organization_id = p_org
      AND id = p_sale

    FOR UPDATE;

    IF v_sale.status <> 'draft' THEN
        RAISE EXCEPTION 'Sale cannot be confirmed'
            USING ERRCODE = '23505';
    END IF;

    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        v_sale.warehouse_id
    );

    IF NOT EXISTS (
        SELECT 1
        FROM commerce_sales.sale_lines
        WHERE organization_id = p_org
          AND sale_id = p_sale
    ) OR EXISTS (
        SELECT 1

        FROM commerce_sales.sale_lines AS l

        WHERE l.organization_id = p_org
          AND l.sale_id = p_sale

          AND (
              NOT commerce_inventory.lot_is_eligible(
                  p_org,
                  l.lot_id
              )

              OR l.price_revision IS DISTINCT FROM (
                  SELECT MAX(vp.revision)
                  FROM commerce_catalog.variant_prices AS vp
                  WHERE vp.organization_id = p_org
                    AND vp.variant_id = l.variant_id
              )
          )
    ) THEN
        RAISE EXCEPTION
            'Sale quotation is no longer valid'
            USING ERRCODE = '23505';
    END IF;

    UPDATE commerce_sales.sales

    SET
        status = 'confirmed',
        confirmed_at = clock_timestamp()

    WHERE organization_id = p_org
      AND id = p_sale;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.record_tender(
    p_org UUID,
    p_actor UUID,
    p_sale UUID,
    p_type TEXT,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_position commerce_sales.sale_position%ROWTYPE;

    v_original commerce_sales.payment_entries%ROWTYPE;

    v_amount NUMERIC;
    v_previously_refunded NUMERIC;

    v_method TEXT;
    v_reference TEXT;
    v_reason TEXT;

    v_original_id UUID;
    v_payment_id UUID;
BEGIN
    IF p_data IS NULL
       OR jsonb_typeof(p_data) <> 'object'
    THEN
        RAISE EXCEPTION 'Invalid payment payload'
            USING ERRCODE = '22023';
    END IF;

    PERFORM 1
    FROM commerce_sales.sales
    WHERE organization_id = p_org
      AND id = p_sale
    FOR UPDATE;

    SELECT *
    INTO STRICT v_position

    FROM commerce_sales.sale_position

    WHERE organization_id = p_org
      AND id = p_sale;

    IF v_position.status <> 'completed' THEN
        RAISE EXCEPTION 'Sale is not completed'
            USING ERRCODE = '23505';
    END IF;

    v_amount :=
        commerce_sales.validate_amount(
            (p_data ->> 'amount')::NUMERIC,
            v_position.settlement_scale,
            FALSE
        );

    v_reference := NULLIF(
        btrim(p_data ->> 'external_reference'),
        ''
    );

    v_reason := btrim(
        COALESCE(p_data ->> 'reason', '')
    );


    IF p_type = 'payment' THEN

        IF v_amount > v_position.outstanding_amount THEN
            RAISE EXCEPTION
                'Payment exceeds outstanding amount'
                USING ERRCODE = '23505';
        END IF;

        v_method := p_data ->> 'method';


    ELSIF p_type = 'refund' THEN

        IF v_reason = '' THEN
            RAISE EXCEPTION 'Refund reason required'
                USING ERRCODE = '22023';
        END IF;

        IF v_amount > v_position.refund_due THEN
            RAISE EXCEPTION
                'Refund exceeds refundable balance'
                USING ERRCODE = '23505';
        END IF;

        v_original_id :=
            (p_data ->> 'original_payment_id')::UUID;

        SELECT *
        INTO v_original

        FROM commerce_sales.payment_entries

        WHERE organization_id = p_org
          AND sale_id = p_sale
          AND id = v_original_id
          AND entry_type = 'payment'

        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Original payment unavailable'
                USING ERRCODE = '22023';
        END IF;


        SELECT COALESCE(SUM(amount), 0)
        INTO v_previously_refunded

        FROM commerce_sales.payment_entries

        WHERE organization_id = p_org
          AND sale_id = p_sale
          AND original_payment_id = v_original_id
          AND entry_type = 'refund';

        IF v_amount >
            v_original.amount - v_previously_refunded
        THEN
            RAISE EXCEPTION
                'Refund exceeds original payment'
                USING ERRCODE = '23505';
        END IF;

        v_method := v_original.method;

    ELSE

        RAISE EXCEPTION 'Invalid payment entry type'
            USING ERRCODE = '22023';

    END IF;


    IF v_method IS NULL
       OR v_method NOT IN (
           'cash',
           'mobile_money',
           'bank_transfer',
           'card'
       )
    THEN
        RAISE EXCEPTION 'Unsupported payment method'
            USING ERRCODE = '22023';
    END IF;

    IF v_method <> 'cash'
       AND v_reference IS NULL
    THEN
        RAISE EXCEPTION 'External reference required'
            USING ERRCODE = '22023';
    END IF;


    INSERT INTO commerce_sales.payment_entries (
        organization_id,
        sale_id,
        entry_type,
        method,
        amount,
        external_reference,
        original_payment_id,
        actor_principal_id,
        reason
    )
    VALUES (
        p_org,
        p_sale,
        p_type,
        v_method,
        v_amount,
        v_reference,
        v_original_id,
        p_actor,
        v_reason
    )
    RETURNING id INTO v_payment_id;

    RETURN v_payment_id;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.complete_sale(
    p_org UUID,
    p_actor UUID,
    p_role TEXT,
    p_request UUID,
    p_sale UUID,
    p_payments JSONB
)
RETURNS BIGINT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_sale commerce_sales.sales%ROWTYPE;

    v_line commerce_sales.sale_lines%ROWTYPE;

    v_inventory_operation UUID;
    v_cogs NUMERIC;
    v_receipt BIGINT;

    v_payment JSONB;
    v_payment_id UUID;
BEGIN
    SELECT *
    INTO STRICT v_sale

    FROM commerce_sales.sales

    WHERE organization_id = p_org
      AND id = p_sale

    FOR UPDATE;

    IF v_sale.status <> 'confirmed' THEN
        RAISE EXCEPTION 'Sale is not confirmed'
            USING ERRCODE = '23505';
    END IF;

    IF jsonb_typeof(p_payments)
        IS DISTINCT FROM 'array'
    THEN
        RAISE EXCEPTION 'Invalid payment collection'
            USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_payments) > 20 THEN
        RAISE EXCEPTION 'Too many initial payments'
            USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_payments) > 0
       AND NOT commerce_sales.role_has_permission(
           p_role, 'sales.payment'
       )
    THEN
        RAISE EXCEPTION 'Payment authority denied'
            USING ERRCODE = '42501';
    END IF;


    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        v_sale.warehouse_id
    );


    FOR v_line IN

        SELECT *

        FROM commerce_sales.sale_lines

        WHERE organization_id = p_org
          AND sale_id = p_sale

        ORDER BY lot_id, id

        FOR UPDATE

    LOOP

        v_inventory_operation :=
            commerce_sales.post_inventory(
                p_org,
                p_actor,
                p_role,
                p_request,
                p_sale,
                v_line.id,
                v_sale.warehouse_id,
                v_line.lot_id,
                v_line.quantity,
                v_line.reservation_id,
                'checkout'
            );

        SELECT -value_delta
        INTO STRICT v_cogs

        FROM commerce_inventory.stock_movements

        WHERE organization_id = p_org
          AND operation_id = v_inventory_operation;

        UPDATE commerce_sales.sale_lines

        SET
            inventory_operation_id =
                v_inventory_operation,

            cogs = v_cogs

        WHERE organization_id = p_org
          AND sale_id = p_sale
          AND id = v_line.id;

    END LOOP;


    INSERT INTO commerce_sales.receipt_counters (
        organization_id,
        last_number
    )
    VALUES (p_org, 1)

    ON CONFLICT (organization_id)

    DO UPDATE SET
        last_number =
            commerce_sales.receipt_counters.last_number + 1

    RETURNING last_number INTO v_receipt;


    UPDATE commerce_sales.sales

    SET
        status = 'completed',
        receipt_number = v_receipt,
        completed_at = clock_timestamp(),
        completed_by = p_actor

    WHERE organization_id = p_org
      AND id = p_sale;


    FOR v_payment IN

        SELECT value
        FROM jsonb_array_elements(p_payments)

    LOOP

        v_payment_id :=
            commerce_sales.record_tender(
                p_org,
                p_actor,
                p_sale,
                'payment',
                v_payment
            );

        INSERT INTO commerce_sales.sale_events (
            organization_id,
            sale_id,
            actor_principal_id,
            request_id,
            event_type,
            entity_id
        )
        VALUES (
            p_org,
            p_sale,
            p_actor,
            p_request,
            'payment.record',
            v_payment_id
        );

    END LOOP;

    RETURN v_receipt;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.record_return(
    p_org UUID,
    p_actor UUID,
    p_role TEXT,
    p_request UUID,
    p_sale UUID,
    p_data JSONB
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_sale commerce_sales.sales%ROWTYPE;
    v_line commerce_sales.sale_lines%ROWTYPE;

    v_return_id UUID;
    v_inventory_operation UUID;

    v_quantity NUMERIC;
    v_previous_quantity NUMERIC;

    v_previous_credit NUMERIC;
    v_previous_cost NUMERIC;

    v_credit NUMERIC;
    v_allocated_cost NUMERIC;

    v_restock BOOLEAN;
    v_reason TEXT;
BEGIN
    SELECT *
    INTO STRICT v_sale

    FROM commerce_sales.sales

    WHERE organization_id = p_org
      AND id = p_sale

    FOR UPDATE;

    IF v_sale.status <> 'completed' THEN
        RAISE EXCEPTION 'Sale cannot be returned'
            USING ERRCODE = '23505';
    END IF;


    SELECT *
    INTO v_line

    FROM commerce_sales.sale_lines

    WHERE organization_id = p_org
      AND sale_id = p_sale
      AND id =
          (p_data ->> 'sale_line_id')::UUID

    FOR UPDATE;

    IF NOT FOUND OR v_line.cogs IS NULL THEN
        RAISE EXCEPTION 'Sale line unavailable'
            USING ERRCODE = '22023';
    END IF;


    v_quantity :=
        (p_data ->> 'quantity')::NUMERIC;

    v_restock :=
        (p_data ->> 'restock')::BOOLEAN;

    v_reason := btrim(
        COALESCE(p_data ->> 'reason', '')
    );

    IF v_restock IS NULL OR v_reason = '' THEN
        RAISE EXCEPTION 'Return disposition required'
            USING ERRCODE = '22023';
    END IF;

    PERFORM commerce_inventory.validate_quantity(
        p_org,
        v_line.lot_id,
        v_quantity
    );


    SELECT
        COALESCE(SUM(quantity), 0),
        COALESCE(SUM(credit_amount), 0),
        COALESCE(SUM(allocated_original_cost), 0)

    INTO
        v_previous_quantity,
        v_previous_credit,
        v_previous_cost

    FROM commerce_sales.sale_returns

    WHERE organization_id = p_org
      AND sale_id = p_sale
      AND sale_line_id = v_line.id;


    IF v_previous_quantity + v_quantity
        > v_line.quantity
    THEN
        RAISE EXCEPTION
            'Return exceeds original sold quantity'
            USING ERRCODE = '23505';
    END IF;


    IF v_previous_quantity + v_quantity
        = v_line.quantity
    THEN

        v_credit :=
            v_line.net_amount - v_previous_credit;

        v_allocated_cost :=
            v_line.cogs - v_previous_cost;

    ELSE

        v_credit :=
            round(
                v_line.net_amount
                * (
                    v_previous_quantity + v_quantity
                )
                / v_line.quantity,
                v_sale.settlement_scale
            )
            - v_previous_credit;

        v_allocated_cost :=
            round(
                v_line.cogs
                * (
                    v_previous_quantity + v_quantity
                )
                / v_line.quantity,
                6
            )
            - v_previous_cost;

    END IF;


    IF v_restock THEN

        v_inventory_operation :=
            commerce_sales.post_inventory(
                p_org,
                p_actor,
                p_role,
                p_request,
                p_sale,
                v_line.id,
                v_sale.warehouse_id,
                v_line.lot_id,
                v_quantity,
                NULL,
                'return',
                v_allocated_cost
            );

    END IF;


    INSERT INTO commerce_sales.sale_returns (
        organization_id,
        sale_id,
        sale_line_id,
        quantity,
        credit_amount,
        allocated_original_cost,
        restock,
        inventory_operation_id,
        reason,
        actor_principal_id
    )
    VALUES (
        p_org,
        p_sale,
        v_line.id,
        v_quantity,
        v_credit,
        v_allocated_cost,
        v_restock,
        v_inventory_operation,
        v_reason,
        p_actor
    )
    RETURNING id INTO v_return_id;

    RETURN v_return_id;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.customer_command(
    p_actor UUID,
    p_session_version UUID,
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
    v_permission TEXT;
    v_role TEXT;

    v_command UUID;

    v_existing
        commerce_sales.sale_commands%ROWTYPE;

    v_sale commerce_sales.sales%ROWTYPE;

    v_sale_id UUID;
    v_entity UUID;
    v_warehouse UUID;

    v_receipt BIGINT;
    v_result JSONB;
BEGIN
    IF p_key IS NULL
       OR p_data IS NULL
       OR jsonb_typeof(p_data) <> 'object'
       OR octet_length(p_data::TEXT) > 131072
    THEN
        RAISE EXCEPTION 'Invalid sales command'
            USING ERRCODE = '22023';
    END IF;


    v_permission := CASE p_action

        WHEN 'customer.create'
            THEN 'sales.customer'

        WHEN 'draft.create'
            THEN 'sales.write'

        WHEN 'confirm'
            THEN 'sales.write'

        WHEN 'complete'
            THEN 'sales.write'

        WHEN 'cancel'
            THEN 'sales.write'

        WHEN 'payment.record'
            THEN 'sales.payment'

        WHEN 'return.record'
            THEN 'sales.return'

        WHEN 'refund.record'
            THEN 'sales.refund'

        ELSE NULL
    END;

    IF v_permission IS NULL THEN
        RAISE EXCEPTION 'Unsupported sales command'
            USING ERRCODE = '22023';
    END IF;


    v_role := commerce_sales.require_permission(
        p_actor,
        p_session_version,
        p_org,
        v_permission,
        p_request
    );


    IF p_action = 'draft.create' THEN

        v_warehouse :=
            (p_data ->> 'warehouse_id')::UUID;

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse,
            FALSE
        );

    ELSIF p_action <> 'customer.create' THEN

        v_sale_id :=
            (p_data ->> 'sale_id')::UUID;

        SELECT *
        INTO v_sale

        FROM commerce_sales.sales

        WHERE organization_id = p_org
          AND id = v_sale_id

        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Sale unavailable'
                USING ERRCODE = '42501';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_sale.warehouse_id,
            FALSE
        );

    END IF;


    INSERT INTO commerce_sales.sale_commands (
        organization_id,
        actor_principal_id,
        request_id,
        idempotency_key,
        action,
        request_payload
    )
    VALUES (
        p_org,
        p_actor,
        p_request,
        p_key,
        p_action,
        p_data
    )

    ON CONFLICT (
        organization_id,
        actor_principal_id,
        idempotency_key
    )
    DO NOTHING

    RETURNING id INTO v_command;


    IF NOT FOUND THEN

        SELECT *
        INTO STRICT v_existing

        FROM commerce_sales.sale_commands

        WHERE organization_id = p_org
          AND actor_principal_id = p_actor
          AND idempotency_key = p_key

        FOR UPDATE;

        IF v_existing.action <> p_action
           OR v_existing.request_payload
                IS DISTINCT FROM p_data
        THEN
            RAISE EXCEPTION 'Idempotency conflict'
                USING ERRCODE = '23505';
        END IF;

        IF v_existing.result_payload IS NULL THEN
            RAISE EXCEPTION 'Incomplete sales command'
                USING ERRCODE = '55000';
        END IF;

        RETURN v_existing.result_payload
            || jsonb_build_object('replayed', TRUE);

    END IF;


    CASE p_action
"""

SQL += r"""

    WHEN 'customer.create' THEN

        INSERT INTO commerce_crm.customers (
            organization_id,
            display_name,
            external_reference,
            created_by
        )
        VALUES (
            p_org,
            btrim(p_data ->> 'display_name'),
            NULLIF(
                btrim(p_data ->> 'external_reference'),
                ''
            ),
            p_actor
        )
        RETURNING id INTO v_entity;

        v_result := jsonb_build_object(
            'customer_id', v_entity
        );


    WHEN 'draft.create' THEN

        v_sale_id :=
            commerce_sales.create_draft(
                p_org,
                p_actor,
                v_role,
                p_data
            );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'status', 'draft'
        );


    WHEN 'confirm' THEN

        PERFORM commerce_sales.confirm_sale(
            p_org,
            p_actor,
            v_sale_id
        );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'status', 'confirmed'
        );


    WHEN 'complete' THEN

        v_receipt :=
            commerce_sales.complete_sale(
                p_org,
                p_actor,
                v_role,
                p_request,
                v_sale_id,

                COALESCE(
                    p_data -> 'payments',
                    '[]'::JSONB
                )
            );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'status', 'completed',
            'receipt_number',
                'S-' || lpad(
                    v_receipt::TEXT, 12, '0'
                )
        );


    WHEN 'cancel' THEN

        IF v_sale.status NOT IN (
            'draft', 'confirmed'
        ) THEN
            RAISE EXCEPTION
                'Completed sale cannot be cancelled'
                USING ERRCODE = '23505';
        END IF;

        IF v_sale.created_by <> p_actor
           AND v_role NOT IN (
               'owner', 'admin', 'manager'
           )
        THEN
            RAISE EXCEPTION 'Cancellation denied'
                USING ERRCODE = '42501';
        END IF;

        UPDATE commerce_sales.sales

        SET
            status = 'cancelled',
            cancelled_at = clock_timestamp()

        WHERE organization_id = p_org
          AND id = v_sale_id;

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'status', 'cancelled'
        );


    WHEN 'payment.record' THEN

        v_entity :=
            commerce_sales.record_tender(
                p_org,
                p_actor,
                v_sale_id,
                'payment',
                p_data
            );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'payment_id', v_entity
        );


    WHEN 'return.record' THEN

        v_entity :=
            commerce_sales.record_return(
                p_org,
                p_actor,
                v_role,
                p_request,
                v_sale_id,
                p_data
            );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'return_id', v_entity
        );


    WHEN 'refund.record' THEN

        v_entity :=
            commerce_sales.record_tender(
                p_org,
                p_actor,
                v_sale_id,
                'refund',
                p_data
            );

        v_result := jsonb_build_object(
            'sale_id', v_sale_id,
            'refund_id', v_entity
        );


    ELSE

        RAISE EXCEPTION 'Unsupported sales action'
            USING ERRCODE = '22023';

    END CASE;


    IF v_sale_id IS NOT NULL THEN

        INSERT INTO commerce_sales.sale_events (
            organization_id,
            sale_id,
            actor_principal_id,
            request_id,
            event_type,
            entity_id
        )
        VALUES (
            p_org,
            v_sale_id,
            p_actor,
            p_request,
            p_action,
            COALESCE(v_entity, v_sale_id)
        );

    END IF;


    v_result := v_result || jsonb_build_object(
        'command_id', v_command,
        'replayed', FALSE
    );

    UPDATE commerce_sales.sale_commands

    SET result_payload = v_result

    WHERE organization_id = p_org
      AND id = v_command;

    RETURN v_result;
END;
$function$;
"""

SQL += r"""
CREATE VIEW commerce_sales.reconciliation
WITH (security_invoker = TRUE)
AS
SELECT
    s.organization_id,
    s.id AS sale_id,
    s.warehouse_id,
    s.branch_id,
    s.status,

    s.gross_amount,
    COALESCE(t.gross, 0) AS line_gross,

    s.net_amount,
    COALESCE(t.net, 0) AS line_net,

    (
        COALESCE(t.line_count, 0) > 0

        AND s.gross_amount = COALESCE(t.gross, 0)

        AND s.line_discount_total
            = COALESCE(t.line_discount, 0)

        AND s.transaction_discount
            = COALESCE(t.allocated_discount, 0)

        AND s.net_amount = COALESCE(t.net, 0)

        AND NOT EXISTS (
            SELECT 1

            FROM commerce_sales.sale_lines AS l

            WHERE l.organization_id = s.organization_id
              AND l.sale_id = s.id

              AND (
                  (
                      s.status <> 'completed'
                      AND l.inventory_operation_id IS NOT NULL
                  )
                  OR
                  (
                      s.status = 'completed'

                      AND (
                          l.cogs IS NULL
                          OR l.inventory_operation_id IS NULL

                          OR (
                              SELECT COUNT(*)
                              FROM commerce_inventory.stock_movements AS m
                              WHERE m.organization_id =
                                  l.organization_id
                                AND m.operation_id =
                                  l.inventory_operation_id
                          ) <> 1

                          OR NOT EXISTS (
                              SELECT 1

                              FROM commerce_inventory.stock_movements AS m

                              JOIN commerce_inventory.inventory_operations AS op
                                ON op.organization_id =
                                    m.organization_id
                               AND op.id = m.operation_id

                              WHERE m.organization_id =
                                  l.organization_id
                                AND m.operation_id =
                                  l.inventory_operation_id

                                AND m.warehouse_id =
                                    s.warehouse_id

                                AND m.lot_id = l.lot_id
                                AND m.quantity_delta = -l.quantity
                                AND m.value_delta = -l.cogs

                                AND m.movement_type = CASE
                                    WHEN l.reservation_id IS NULL
                                    THEN 'issue'
                                    ELSE 'consume'
                                END

                                AND op.operation_type = CASE
                                    WHEN l.reservation_id IS NULL
                                    THEN 'sale.issue'
                                    ELSE 'sale.consume'
                                END

                                AND op.request_payload ->> 'sale_id'
                                    = s.id::TEXT

                                AND op.request_payload ->> 'sale_line_id'
                                    = l.id::TEXT
                          )
                      )
                  )
              )
        )

        AND NOT EXISTS (
            SELECT 1

            FROM commerce_sales.sale_lines AS l

            JOIN LATERAL (
                SELECT
                    COALESCE(SUM(quantity), 0) AS q,
                    COALESCE(SUM(credit_amount), 0) AS credit,
                    COALESCE(
                        SUM(allocated_original_cost), 0
                    ) AS cost

                FROM commerce_sales.sale_returns AS r

                WHERE r.organization_id =
                    l.organization_id
                  AND r.sale_id = l.sale_id
                  AND r.sale_line_id = l.id
            ) AS x ON TRUE

            WHERE l.organization_id = s.organization_id
              AND l.sale_id = s.id

              AND (
                  x.q > l.quantity
                  OR x.credit > l.net_amount
                  OR x.cost > COALESCE(l.cogs, 0)

                  OR (
                      x.q = l.quantity
                      AND (
                          x.credit <> l.net_amount
                          OR x.cost <> l.cogs
                      )
                  )
              )
        )

        AND NOT EXISTS (
            SELECT 1

            FROM commerce_sales.sale_returns AS r

            JOIN commerce_sales.sale_lines AS l
              ON l.organization_id = r.organization_id
             AND l.sale_id = r.sale_id
             AND l.id = r.sale_line_id

            WHERE r.organization_id = s.organization_id
              AND r.sale_id = s.id

              AND r.restock

              AND (
                  (
                      SELECT COUNT(*)

                      FROM commerce_inventory.stock_movements AS m

                      WHERE m.organization_id =
                          r.organization_id
                        AND m.operation_id =
                            r.inventory_operation_id

                  ) <> 1

                  OR NOT EXISTS (
                      SELECT 1

                      FROM commerce_inventory.stock_movements AS m

                      JOIN commerce_inventory.inventory_operations AS op
                        ON op.organization_id = m.organization_id
                       AND op.id = m.operation_id

                      WHERE m.organization_id =
                          r.organization_id
                        AND m.operation_id =
                            r.inventory_operation_id

                        AND m.warehouse_id =
                            s.warehouse_id

                        AND m.lot_id = l.lot_id
                        AND m.movement_type = 'receipt'
                        AND m.quantity_delta = r.quantity
                        AND m.value_delta = r.cogs_reversed
                        AND op.operation_type = 'sale.return'

                        AND op.request_payload ->> 'sale_id'
                            = s.id::TEXT

                        AND op.request_payload ->> 'sale_line_id'
                            = l.id::TEXT
                  )
              )
        )

        AND s.total_paid <= s.net_amount
        AND s.total_refunded <= s.total_paid
        AND s.total_refunded <= s.return_credit
        AND s.return_credit <= s.net_amount

        AND (
            s.status = 'completed'
            OR (
                s.total_paid = 0
                AND s.total_refunded = 0
                AND NOT s.any_returned
            )
        )

        AND NOT EXISTS (
            SELECT 1

            FROM commerce_sales.payment_entries AS p

            WHERE p.organization_id = s.organization_id
              AND p.sale_id = s.id
              AND p.entry_type = 'payment'

              AND p.amount < COALESCE(
                  (
                      SELECT SUM(r.amount)

                      FROM commerce_sales.payment_entries AS r

                      WHERE r.organization_id =
                          p.organization_id
                        AND r.sale_id = p.sale_id
                        AND r.entry_type = 'refund'
                        AND r.original_payment_id = p.id
                  ),
                  0
              )
        )

    ) AS is_consistent

FROM commerce_sales.sale_position AS s

LEFT JOIN LATERAL (
    SELECT
        COUNT(*) AS line_count,
        SUM(gross_amount) AS gross,
        SUM(net_amount) AS net,
        SUM(line_discount) AS line_discount,
        SUM(allocated_discount)
            AS allocated_discount

    FROM commerce_sales.sale_lines AS l

    WHERE l.organization_id = s.organization_id
      AND l.sale_id = s.id
) AS t ON TRUE;
"""

SQL += r"""
CREATE FUNCTION commerce_sales.customer_read(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_resource TEXT,
    p_sale UUID,
    p_warehouse UUID,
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
    v_permission TEXT;
    v_sale commerce_sales.sales%ROWTYPE;
    v_result JSONB;
BEGIN
    v_permission := CASE

        WHEN p_resource IN (
            'profit', 'reconciliation'
        )
        THEN 'sales.cost'

        WHEN p_resource = 'payments'
        THEN 'sales.payment'

        WHEN p_resource = 'customers'
        THEN 'sales.customer'

        WHEN p_resource = 'events'
        THEN 'sales.audit'

        ELSE 'sales.read'

    END;

    PERFORM commerce_sales.require_permission(
        p_actor,
        p_session_version,
        p_org,
        v_permission,
        p_request
    );

    IF p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 100
       OR p_offset IS NULL
       OR p_offset NOT BETWEEN 0 AND 100000
    THEN
        RAISE EXCEPTION 'Invalid pagination'
            USING ERRCODE = '22023';
    END IF;


    IF p_warehouse IS NOT NULL THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org, p_actor, p_warehouse, FALSE
        );

    END IF;


    IF p_sale IS NOT NULL THEN

        SELECT *
        INTO v_sale

        FROM commerce_sales.sales

        WHERE organization_id = p_org
          AND id = p_sale;

        IF NOT FOUND
           OR (
               p_warehouse IS NOT NULL
               AND v_sale.warehouse_id <> p_warehouse
           )
        THEN
            RAISE EXCEPTION 'Sale unavailable'
                USING ERRCODE = '42501';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_sale.warehouse_id,
            FALSE
        );

    END IF;


    IF p_resource IN (
        'lines',
        'payments',
        'returns',
        'events'
    ) AND p_sale IS NULL THEN

        RAISE EXCEPTION 'Sale identifier required'
            USING ERRCODE = '22023';

    END IF;


    CASE p_resource

    WHEN 'sales', 'profit' THEN

        SELECT jsonb_agg(
            jsonb_build_object(
                'id', x.id,
                'branch_id', x.branch_id,
                'warehouse_id', x.warehouse_id,
                'customer_id', x.customer_id,

                'status', x.commercial_status,
                'lifecycle_status', x.status,
                'payment_status', x.payment_status,
                'return_status', x.return_status,

                'currency_code', x.currency_code,
                'gross_amount', x.gross_amount::TEXT,
                'line_discount_total',
                    x.line_discount_total::TEXT,
                'transaction_discount',
                    x.transaction_discount::TEXT,
                'net_amount', x.net_amount::TEXT,
                'return_credit', x.return_credit::TEXT,

                'net_revenue', CASE
                    WHEN x.status = 'completed'
                    THEN x.net_revenue::TEXT
                    ELSE NULL
                END,

                'total_paid', x.total_paid::TEXT,
                'total_refunded', x.total_refunded::TEXT,
                'net_received', x.net_received::TEXT,

                'outstanding_amount',
                    x.outstanding_amount::TEXT,

                'refund_due', x.refund_due::TEXT,

                'receipt_number', CASE
                    WHEN x.receipt_number IS NOT NULL
                    THEN 'S-' || lpad(
                        x.receipt_number::TEXT,
                        12,
                        '0'
                    )
                    ELSE NULL
                END,

                'created_at', x.created_at,
                'completed_at', x.completed_at
            )
            ||
            CASE
                WHEN p_resource = 'profit'
                THEN jsonb_build_object(
                    'original_cogs',
                        x.original_cogs::TEXT,

                    'reversed_cogs',
                        x.reversed_cogs::TEXT,

                    'net_cogs',
                        x.net_cogs::TEXT,

                    'gross_profit',
                        x.gross_profit::TEXT,

                    'gross_margin_percent',
                        round(
                            x.gross_profit * 100
                            / NULLIF(x.net_revenue, 0),
                            4
                        )::TEXT
                )
                ELSE '{}'::JSONB
            END

            ORDER BY x.created_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT s.*

            FROM commerce_sales.sale_position AS s

            WHERE s.organization_id = p_org

              AND (
                  p_sale IS NULL
                  OR s.id = p_sale
              )

              AND (
                  p_warehouse IS NULL
                  OR s.warehouse_id = p_warehouse
              )

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  s.branch_id
              )

              AND (
                  p_resource <> 'profit'
                  OR s.status = 'completed'
              )

            ORDER BY s.created_at DESC, s.id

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
                line_number,
                variant_id,
                lot_id,
                reservation_id,
                product_name,
                variant_name,
                sku,
                unit_code,
                price_revision,

                quantity::TEXT,
                unit_price::TEXT,
                gross_amount::TEXT,
                line_discount::TEXT,
                allocated_discount::TEXT,
                net_amount::TEXT

            FROM commerce_sales.sale_lines

            WHERE organization_id = p_org
              AND sale_id = p_sale

            ORDER BY line_number
            LIMIT p_limit OFFSET p_offset
        ) AS x;
"""

SQL += r"""

    WHEN 'payments' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.occurred_at, x.id
        )
        INTO v_result

        FROM (
            SELECT
                id,
                entry_type,
                method,
                amount::TEXT,
                external_reference,
                original_payment_id,
                actor_principal_id,
                reason,
                occurred_at

            FROM commerce_sales.payment_entries

            WHERE organization_id = p_org
              AND sale_id = p_sale

            ORDER BY occurred_at, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'returns' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.occurred_at, x.id
        )
        INTO v_result

        FROM (
            SELECT
                id,
                sale_line_id,
                quantity::TEXT,
                credit_amount::TEXT,
                restock,
                reason,
                occurred_at

            FROM commerce_sales.sale_returns

            WHERE organization_id = p_org
              AND sale_id = p_sale

            ORDER BY occurred_at, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'customers' THEN

        IF p_sale IS NOT NULL
           OR p_warehouse IS NOT NULL
        THEN
            RAISE EXCEPTION
                'Customer registry is organization-wide'
                USING ERRCODE = '22023';
        END IF;

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.display_name, x.id
        )
        INTO v_result

        FROM (
            SELECT
                id,
                display_name,
                external_reference,
                created_at

            FROM commerce_crm.customers

            WHERE organization_id = p_org

            ORDER BY display_name, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'events' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.occurred_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                id,
                actor_principal_id,
                request_id,
                event_type,
                entity_id,
                occurred_at

            FROM commerce_sales.sale_events

            WHERE organization_id = p_org
              AND sale_id = p_sale

            ORDER BY occurred_at DESC, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'reconciliation' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.sale_id
        )
        INTO v_result

        FROM (
            SELECT
                sale_id,
                warehouse_id,
                status,
                gross_amount::TEXT,
                line_gross::TEXT,
                net_amount::TEXT,
                line_net::TEXT,
                is_consistent

            FROM commerce_sales.reconciliation AS r

            WHERE r.organization_id = p_org

              AND (
                  p_sale IS NULL
                  OR r.sale_id = p_sale
              )

              AND (
                  p_warehouse IS NULL
                  OR r.warehouse_id = p_warehouse
              )

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  r.branch_id
              )

            ORDER BY sale_id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    ELSE

        RAISE EXCEPTION 'Unsupported sales resource'
            USING ERRCODE = '22023';

    END CASE;

    RETURN COALESCE(
        v_result,
        '[]'::JSONB
    );
END;
$function$;
"""

SQL += r"""
REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_sales
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON commerce_crm.customers
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_sales
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


GRANT EXECUTE ON FUNCTION
    commerce_sales.customer_command(
        UUID,
        UUID,
        UUID,
        UUID,
        TEXT,
        JSONB,
        UUID
    ),

    commerce_sales.customer_read(
        UUID,
        UUID,
        UUID,
        TEXT,
        UUID,
        UUID,
        INTEGER,
        INTEGER,
        UUID
    )

TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0001_sales_foundation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
