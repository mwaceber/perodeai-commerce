from django.db import migrations

SQL = r"""
INSERT INTO tenancy.role_permissions (
    role_code,
    permission_code
)
SELECT role_code, permission_code

FROM (
    VALUES
        ('owner', 'inventory.read'),
        ('admin', 'inventory.read'),
        ('manager', 'inventory.read'),
        ('staff', 'inventory.read'),
        ('analyst', 'inventory.read'),

        ('owner', 'inventory.warehouse.manage'),
        ('admin', 'inventory.warehouse.manage'),

        ('owner', 'inventory.item.manage'),
        ('admin', 'inventory.item.manage'),

        ('owner', 'inventory.receive'),
        ('admin', 'inventory.receive'),
        ('manager', 'inventory.receive'),

        ('owner', 'inventory.issue'),
        ('admin', 'inventory.issue'),
        ('manager', 'inventory.issue'),

        ('owner', 'inventory.transfer'),
        ('admin', 'inventory.transfer'),
        ('manager', 'inventory.transfer'),

        ('owner', 'inventory.adjust'),
        ('admin', 'inventory.adjust'),

        ('owner', 'inventory.reserve'),
        ('admin', 'inventory.reserve'),
        ('manager', 'inventory.reserve'),
        ('staff', 'inventory.reserve'),

        ('owner', 'inventory.reservation.consume'),
        ('admin', 'inventory.reservation.consume'),
        ('manager', 'inventory.reservation.consume'),

        ('owner', 'inventory.cost.read'),
        ('admin', 'inventory.cost.read'),

        ('owner', 'inventory.reorder.manage'),
        ('admin', 'inventory.reorder.manage'),
        ('manager', 'inventory.reorder.manage'),

        ('owner', 'inventory.audit.read'),
        ('admin', 'inventory.audit.read')

) AS permissions(role_code, permission_code)

ON CONFLICT DO NOTHING;


GRANT USAGE ON SCHEMA commerce_inventory
TO perodeai_app;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.require_permission(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_permission TEXT,
    p_request UUID
)
RETURNS VOID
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

    IF NOT EXISTS (
        SELECT 1
        FROM tenancy.role_permissions
        WHERE role_code = v_role
          AND permission_code = p_permission
    ) THEN
        RAISE EXCEPTION 'Inventory access denied'
            USING ERRCODE = '42501';
    END IF;
END;
$function$;


CREATE FUNCTION commerce_inventory.has_branch_access(
    p_org UUID,
    p_actor UUID,
    p_branch UUID
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT EXISTS (
        SELECT 1

        FROM tenancy.memberships AS m

        JOIN tenancy.branches AS b
          ON b.organization_id = m.organization_id
         AND b.id = p_branch

        WHERE m.organization_id = p_org
          AND m.principal_id = p_actor
          AND m.status = 'active'

          AND (
              m.branch_scope = 'all'

              OR EXISTS (
                  SELECT 1

                  FROM tenancy.branch_assignments AS a

                  WHERE a.organization_id = p_org
                    AND a.principal_id = p_actor
                    AND a.branch_id = p_branch
              )
          )
    );
$function$;


CREATE FUNCTION commerce_inventory.require_warehouse(
    p_org UUID,
    p_actor UUID,
    p_warehouse UUID,
    p_require_active BOOLEAN DEFAULT TRUE
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    PERFORM 1

    FROM commerce_inventory.warehouses AS w

    JOIN tenancy.branches AS b
      ON b.organization_id = w.organization_id
     AND b.id = w.branch_id

    WHERE w.organization_id = p_org
      AND w.id = p_warehouse

      AND commerce_inventory.has_branch_access(
          p_org,
          p_actor,
          w.branch_id
      )

      AND (
          NOT p_require_active
          OR (
              w.is_active
              AND b.status = 'active'
          )
      )

    FOR SHARE OF w, b;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Warehouse unavailable'
            USING ERRCODE = '42501';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.validate_quantity(
    p_org UUID,
    p_lot UUID,
    p_quantity NUMERIC
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_unit TEXT;
BEGIN
    IF p_quantity IS NULL
       OR p_quantity IN (
           'NaN'::NUMERIC,
           'Infinity'::NUMERIC,
           '-Infinity'::NUMERIC
       )
       OR p_quantity <= 0
       OR scale(p_quantity) > 6
       OR p_quantity >= 100000000000000
    THEN
        RAISE EXCEPTION 'Invalid stock quantity'
            USING ERRCODE = '22023';
    END IF;

    SELECT v.unit_code
    INTO v_unit

    FROM commerce_inventory.inventory_lots AS l

    JOIN commerce_inventory.inventory_items AS i
      ON i.organization_id = l.organization_id
     AND i.id = l.item_id

    JOIN commerce_catalog.product_variants AS v
      ON v.organization_id = i.organization_id
     AND v.id = i.variant_id

    WHERE l.organization_id = p_org
      AND l.id = p_lot;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Inventory lot unavailable'
            USING ERRCODE = '22023';
    END IF;

    IF v_unit IN ('EA', 'DOZ')
       AND p_quantity <> trunc(p_quantity)
    THEN
        RAISE EXCEPTION
            'Count-based stock requires whole quantities'
            USING ERRCODE = '22023';
    END IF;
END;
$function$;


CREATE FUNCTION commerce_inventory.validate_unit_cost(
    p_cost NUMERIC
)
RETURNS VOID
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_cost IS NULL
       OR p_cost IN (
           'NaN'::NUMERIC,
           'Infinity'::NUMERIC,
           '-Infinity'::NUMERIC
       )
       OR p_cost < 0
       OR scale(p_cost) > 4
       OR p_cost >= 100000000000000
    THEN
        RAISE EXCEPTION 'Invalid acquisition cost'
            USING ERRCODE = '22023';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.lot_is_eligible(
    p_org UUID,
    p_lot UUID
)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT EXISTS (
        SELECT 1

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

        JOIN tenancy.organizations AS o
          ON o.id = l.organization_id

        WHERE l.organization_id = p_org
          AND l.id = p_lot

          AND p.status = 'active'
          AND v.status = 'active'
          AND p.product_type = 'physical'

          AND (
              l.expires_on IS NULL
              OR l.expires_on >= (
                  statement_timestamp()
                  AT TIME ZONE o.timezone
              )::DATE
          )

          AND EXISTS (
              SELECT 1
              FROM commerce_catalog.variant_prices AS vp
              WHERE vp.organization_id = v.organization_id
                AND vp.variant_id = v.id
          )
    );
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.post_movement(
    p_org UUID,
    p_operation UUID,
    p_warehouse UUID,
    p_lot UUID,
    p_type TEXT,
    p_quantity_delta NUMERIC,
    p_reserved_delta NUMERIC,
    p_value_delta NUMERIC
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_balance commerce_inventory.stock_balances%ROWTYPE;

    v_on_hand NUMERIC;
    v_reserved NUMERIC;
    v_value NUMERIC;
    v_version BIGINT;
BEGIN
    INSERT INTO commerce_inventory.stock_balances (
        organization_id,
        warehouse_id,
        lot_id
    )
    VALUES (
        p_org,
        p_warehouse,
        p_lot
    )
    ON CONFLICT DO NOTHING;

    SELECT *
    INTO STRICT v_balance

    FROM commerce_inventory.stock_balances

    WHERE organization_id = p_org
      AND warehouse_id = p_warehouse
      AND lot_id = p_lot

    FOR UPDATE;

    v_on_hand :=
        v_balance.on_hand + p_quantity_delta;

    v_reserved :=
        v_balance.reserved + p_reserved_delta;

    v_value :=
        v_balance.inventory_value + p_value_delta;

    IF v_on_hand < 0
       OR v_reserved < 0
       OR v_reserved > v_on_hand
       OR v_value < 0
    THEN
        RAISE EXCEPTION 'Insufficient available stock'
            USING ERRCODE = '23505';
    END IF;

    IF v_on_hand = 0 AND v_value <> 0 THEN
        RAISE EXCEPTION 'Nonzero value for empty inventory'
            USING ERRCODE = '23514';
    END IF;

    UPDATE commerce_inventory.stock_balances

    SET
        on_hand = v_on_hand,
        reserved = v_reserved,
        inventory_value = v_value,
        version = version + 1,
        updated_at = clock_timestamp()

    WHERE organization_id = p_org
      AND warehouse_id = p_warehouse
      AND lot_id = p_lot

    RETURNING version INTO v_version;

    INSERT INTO commerce_inventory.stock_movements (
        organization_id,
        operation_id,
        warehouse_id,
        lot_id,
        movement_type,
        quantity_delta,
        reserved_delta,
        value_delta,
        balance_version
    )
    VALUES (
        p_org,
        p_operation,
        p_warehouse,
        p_lot,
        p_type,
        p_quantity_delta,
        p_reserved_delta,
        p_value_delta,
        v_version
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.withdrawal_value(
    p_org UUID,
    p_warehouse UUID,
    p_lot UUID,
    p_quantity NUMERIC,
    p_from_reservation BOOLEAN DEFAULT FALSE
)
RETURNS NUMERIC
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_balance commerce_inventory.stock_balances%ROWTYPE;
    v_value NUMERIC;
BEGIN
    SELECT *
    INTO v_balance

    FROM commerce_inventory.stock_balances

    WHERE organization_id = p_org
      AND warehouse_id = p_warehouse
      AND lot_id = p_lot

    FOR UPDATE;

    IF NOT FOUND
       OR p_quantity > v_balance.on_hand
       OR (
           NOT p_from_reservation
           AND p_quantity > v_balance.available
       )
       OR (
           p_from_reservation
           AND p_quantity > v_balance.reserved
       )
    THEN
        RAISE EXCEPTION 'Insufficient available stock'
            USING ERRCODE = '23505';
    END IF;

    IF p_quantity = v_balance.on_hand THEN

        RETURN v_balance.inventory_value;

    END IF;

    v_value := round(
        v_balance.inventory_value
        * p_quantity
        / v_balance.on_hand,
        6
    );

    RETURN LEAST(
        v_value,
        v_balance.inventory_value
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.customer_command(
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
    v_operation UUID;
    v_existing commerce_inventory.inventory_operations%ROWTYPE;
    v_reservation commerce_inventory.reservations%ROWTYPE;

    v_id UUID;
    v_warehouse UUID;
    v_destination UUID;
    v_lot UUID;
    v_item UUID;
    v_variant UUID;
    v_branch UUID;

    v_quantity NUMERIC;
    v_cost NUMERIC;
    v_value NUMERIC;

    v_tracking TEXT;
    v_direction TEXT;
    v_reason TEXT;
    v_unit TEXT;

    v_minutes INTEGER;
    v_expiry TIMESTAMPTZ;
    v_result JSONB;
BEGIN
    IF p_key IS NULL
       OR p_data IS NULL
       OR jsonb_typeof(p_data) <> 'object'
       OR octet_length(p_data::TEXT) > 32768
    THEN
        RAISE EXCEPTION 'Invalid inventory command'
            USING ERRCODE = '22023';
    END IF;

    v_permission := CASE p_action

        WHEN 'warehouse.create'
            THEN 'inventory.warehouse.manage'

        WHEN 'warehouse.status'
            THEN 'inventory.warehouse.manage'

        WHEN 'item.create'
            THEN 'inventory.item.manage'

        WHEN 'lot.create'
            THEN 'inventory.item.manage'

        WHEN 'receipt'
            THEN 'inventory.receive'

        WHEN 'issue'
            THEN 'inventory.issue'

        WHEN 'transfer'
            THEN 'inventory.transfer'

        WHEN 'adjustment'
            THEN 'inventory.adjust'

        WHEN 'reserve'
            THEN 'inventory.reserve'

        WHEN 'release'
            THEN 'inventory.reserve'

        WHEN 'expire'
            THEN 'inventory.reserve'

        WHEN 'consume'
            THEN 'inventory.reservation.consume'

        WHEN 'reorder.set'
            THEN 'inventory.reorder.manage'

        ELSE NULL
    END;

    IF v_permission IS NULL THEN
        RAISE EXCEPTION 'Unsupported inventory command'
            USING ERRCODE = '22023';
    END IF;

    PERFORM commerce_inventory.require_permission(
        p_actor,
        p_session_version,
        p_org,
        v_permission,
        p_request
    );

    v_warehouse :=
        (p_data ->> 'warehouse_id')::UUID;

    v_destination :=
        (p_data ->> 'destination_warehouse_id')::UUID;

    v_lot :=
        (p_data ->> 'lot_id')::UUID;

    v_reason := btrim(
        COALESCE(p_data ->> 'reason', '')
    );

    -- Recheck branch authority before returning
    -- any previously recorded operation result.

    IF v_warehouse IS NOT NULL THEN
        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse,
            FALSE
        );
    END IF;

    IF v_destination IS NOT NULL THEN
        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_destination,
            FALSE
        );
    END IF;

    IF p_action IN ('release', 'consume', 'expire') THEN

        SELECT *
        INTO v_reservation

        FROM commerce_inventory.reservations

        WHERE organization_id = p_org
          AND id =
              (p_data ->> 'reservation_id')::UUID

        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Reservation unavailable'
                USING ERRCODE = '42501';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_reservation.warehouse_id,
            FALSE
        );

        IF p_action = 'release'
           AND v_reservation.created_by <> p_actor

           AND NOT EXISTS (
               SELECT 1

               FROM tenancy.memberships

               WHERE organization_id = p_org
                 AND principal_id = p_actor
                 AND status = 'active'
                 AND role_code IN (
                     'owner', 'admin', 'manager'
                 )
           )
        THEN
            RAISE EXCEPTION 'Reservation access denied'
                USING ERRCODE = '42501';
        END IF;

    END IF;

    IF p_action = 'warehouse.create' THEN

        v_branch :=
            (p_data ->> 'branch_id')::UUID;

        IF NOT commerce_inventory.has_branch_access(
            p_org,
            p_actor,
            v_branch
        ) THEN
            RAISE EXCEPTION 'Branch unavailable'
                USING ERRCODE = '42501';
        END IF;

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
        p_key,
        p_action,
        p_data,
        v_reason
    )

    ON CONFLICT (
        organization_id,
        actor_principal_id,
        idempotency_key
    )
    DO NOTHING

    RETURNING id INTO v_operation;

    IF NOT FOUND THEN

        SELECT *
        INTO STRICT v_existing

        FROM commerce_inventory.inventory_operations

        WHERE organization_id = p_org
          AND actor_principal_id = p_actor
          AND idempotency_key = p_key

        FOR UPDATE;

        IF v_existing.operation_type <> p_action

           OR v_existing.request_payload
              IS DISTINCT FROM p_data
        THEN
            RAISE EXCEPTION 'Idempotency conflict'
                USING ERRCODE = '23505';
        END IF;

        IF v_existing.result_payload IS NULL THEN
            RAISE EXCEPTION
                'Incomplete inventory operation'
                USING ERRCODE = '55000';
        END IF;

        RETURN v_existing.result_payload
            || jsonb_build_object('replayed', TRUE);

    END IF;


    CASE p_action
"""

SQL += r"""

    WHEN 'warehouse.create' THEN

        PERFORM 1

        FROM tenancy.branches

        WHERE organization_id = p_org
          AND id = v_branch
          AND status = 'active'

        FOR SHARE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Branch unavailable'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_inventory.warehouses (
            organization_id,
            branch_id,
            code,
            name,
            warehouse_type
        )
        VALUES (
            p_org,
            v_branch,
            p_data ->> 'code',
            btrim(p_data ->> 'name'),
            COALESCE(
                p_data ->> 'warehouse_type',
                'general'
            )
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'warehouse_id', v_id
        );


    WHEN 'warehouse.status' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse,
            FALSE
        );

        IF (p_data ->> 'is_active')::BOOLEAN = FALSE

           AND EXISTS (
               SELECT 1

               FROM commerce_inventory.stock_balances

               WHERE organization_id = p_org
                 AND warehouse_id = v_warehouse
                 AND (
                     on_hand > 0
                     OR reserved > 0
                 )
           )
        THEN
            RAISE EXCEPTION
                'Warehouse still contains inventory'
                USING ERRCODE = '23505';
        END IF;

        UPDATE commerce_inventory.warehouses

        SET is_active =
            (p_data ->> 'is_active')::BOOLEAN

        WHERE organization_id = p_org
          AND id = v_warehouse

        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'warehouse_id', v_id
        );
"""

SQL += r"""

    WHEN 'item.create' THEN

        v_variant :=
            (p_data ->> 'variant_id')::UUID;

        v_tracking := COALESCE(
            p_data ->> 'tracking_mode',
            'none'
        );

        PERFORM 1

        FROM commerce_catalog.product_variants AS v

        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id

        WHERE v.organization_id = p_org
          AND v.id = v_variant
          AND p.product_type = 'physical'
          AND p.status <> 'archived'
          AND v.status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION
                'Physical catalogue variant required'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_inventory.inventory_items (
            organization_id,
            variant_id,
            tracking_mode
        )
        VALUES (
            p_org,
            v_variant,
            v_tracking
        )
        RETURNING id INTO v_item;

        IF v_tracking = 'none' THEN

            INSERT INTO commerce_inventory.inventory_lots (
                organization_id,
                item_id,
                lot_code
            )
            VALUES (
                p_org,
                v_item,
                'DEFAULT'
            )
            RETURNING id INTO v_lot;

        END IF;

        v_result := jsonb_build_object(
            'item_id', v_item,
            'default_lot_id', v_lot
        );


    WHEN 'lot.create' THEN

        v_item := (p_data ->> 'item_id')::UUID;

        SELECT tracking_mode
        INTO v_tracking

        FROM commerce_inventory.inventory_items

        WHERE organization_id = p_org
          AND id = v_item;

        IF NOT FOUND OR v_tracking = 'none' THEN
            RAISE EXCEPTION 'Batch tracking unavailable'
                USING ERRCODE = '22023';
        END IF;

        IF v_tracking = 'expiry'
           AND p_data ->> 'expires_on' IS NULL
        THEN
            RAISE EXCEPTION 'Expiration date required'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_inventory.inventory_lots (
            organization_id,
            item_id,
            lot_code,
            manufactured_on,
            expires_on
        )
        VALUES (
            p_org,
            v_item,
            btrim(p_data ->> 'lot_code'),
            (p_data ->> 'manufactured_on')::DATE,
            (p_data ->> 'expires_on')::DATE
        )
        RETURNING id INTO v_lot;

        v_result := jsonb_build_object(
            'lot_id', v_lot
        );
"""

SQL += r"""

    WHEN 'receipt' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        v_quantity :=
            (p_data ->> 'quantity')::NUMERIC;

        v_cost :=
            (p_data ->> 'unit_cost')::NUMERIC;

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        PERFORM commerce_inventory.validate_unit_cost(
            v_cost
        );

        -- Reject receipts for archived catalogue items.

        PERFORM 1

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

        WHERE l.organization_id = p_org
          AND l.id = v_lot
          AND p.status <> 'archived'
          AND v.status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Catalogue item unavailable'
                USING ERRCODE = '22023';
        END IF;

        IF v_reason = '' THEN
            RAISE EXCEPTION 'Receipt reason required'
                USING ERRCODE = '22023';
        END IF;

        v_value := round(
            v_quantity * v_cost,
            6
        );

        PERFORM commerce_inventory.post_movement(
            p_org,
            v_operation,
            v_warehouse,
            v_lot,
            'receipt',
            v_quantity,
            0,
            v_value
        );

        v_result := jsonb_build_object(
            'warehouse_id', v_warehouse,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT
        );
"""

SQL += r"""

    WHEN 'issue' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        v_quantity :=
            (p_data ->> 'quantity')::NUMERIC;

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        IF v_reason = '' THEN
            RAISE EXCEPTION 'Issue reason required'
                USING ERRCODE = '22023';
        END IF;

        v_value :=
            commerce_inventory.withdrawal_value(
                p_org,
                v_warehouse,
                v_lot,
                v_quantity
            );

        PERFORM commerce_inventory.post_movement(
            p_org,
            v_operation,
            v_warehouse,
            v_lot,
            'issue',
            -v_quantity,
            0,
            -v_value
        );

        v_result := jsonb_build_object(
            'warehouse_id', v_warehouse,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT
        );
"""

SQL += r"""

    WHEN 'transfer' THEN

        IF v_warehouse IS NOT DISTINCT FROM
           v_destination
        THEN
            RAISE EXCEPTION
                'Transfer requires distinct warehouses'
                USING ERRCODE = '22023';
        END IF;

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_destination
        );

        v_quantity :=
            (p_data ->> 'quantity')::NUMERIC;

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        IF v_reason = '' THEN
            RAISE EXCEPTION 'Transfer reason required'
                USING ERRCODE = '22023';
        END IF;

        v_value :=
            commerce_inventory.withdrawal_value(
                p_org,
                v_warehouse,
                v_lot,
                v_quantity
            );

        PERFORM commerce_inventory.post_movement(
            p_org,
            v_operation,
            v_warehouse,
            v_lot,
            'transfer_out',
            -v_quantity,
            0,
            -v_value
        );

        PERFORM commerce_inventory.post_movement(
            p_org,
            v_operation,
            v_destination,
            v_lot,
            'transfer_in',
            v_quantity,
            0,
            v_value
        );

        v_result := jsonb_build_object(
            'warehouse_id', v_warehouse,
            'destination_warehouse_id', v_destination,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT
        );
"""

SQL += r"""

    WHEN 'adjustment' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        v_quantity :=
            (p_data ->> 'quantity')::NUMERIC;

        v_direction := p_data ->> 'direction';

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        IF v_reason = '' THEN
            RAISE EXCEPTION
                'Adjustment reason required'
                USING ERRCODE = '22023';
        END IF;

        IF v_direction = 'increase' THEN

            v_cost :=
                (p_data ->> 'unit_cost')::NUMERIC;

            PERFORM commerce_inventory.validate_unit_cost(
                v_cost
            );

            v_value := round(
                v_quantity * v_cost,
                6
            );

            PERFORM commerce_inventory.post_movement(
                p_org,
                v_operation,
                v_warehouse,
                v_lot,
                'adjustment_in',
                v_quantity,
                0,
                v_value
            );

        ELSIF v_direction = 'decrease' THEN

            IF p_data ->> 'unit_cost' IS NOT NULL THEN
                RAISE EXCEPTION 'Unexpected unit cost'
                    USING ERRCODE = '22023';
            END IF;

            v_value :=
                commerce_inventory.withdrawal_value(
                    p_org,
                    v_warehouse,
                    v_lot,
                    v_quantity
                );

            PERFORM commerce_inventory.post_movement(
                p_org,
                v_operation,
                v_warehouse,
                v_lot,
                'adjustment_out',
                -v_quantity,
                0,
                -v_value
            );

        ELSE

            RAISE EXCEPTION 'Invalid adjustment direction'
                USING ERRCODE = '22023';

        END IF;

        v_result := jsonb_build_object(
            'warehouse_id', v_warehouse,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT,
            'direction', v_direction
        );
"""

SQL += r"""

    WHEN 'reserve' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        v_quantity :=
            (p_data ->> 'quantity')::NUMERIC;

        PERFORM commerce_inventory.validate_quantity(
            p_org,
            v_lot,
            v_quantity
        );

        IF NOT commerce_inventory.lot_is_eligible(
            p_org,
            v_lot
        ) THEN
            RAISE EXCEPTION
                'Inventory is not eligible for reservation'
                USING ERRCODE = '22023';
        END IF;

        v_minutes :=
            (p_data ->> 'expires_in_minutes')::INTEGER;

        IF v_minutes IS NULL
           OR v_minutes NOT BETWEEN 1 AND 1440
        THEN
            RAISE EXCEPTION
                'Invalid reservation lifetime'
                USING ERRCODE = '22023';
        END IF;

        v_expiry := clock_timestamp()
            + make_interval(mins => v_minutes);

        PERFORM commerce_inventory.post_movement(
            p_org,
            v_operation,
            v_warehouse,
            v_lot,
            'reserve',
            0,
            v_quantity,
            0
        );

        INSERT INTO commerce_inventory.reservations (
            organization_id,
            warehouse_id,
            lot_id,
            created_by,
            quantity,
            expires_at,
            created_operation_id
        )
        VALUES (
            p_org,
            v_warehouse,
            v_lot,
            p_actor,
            v_quantity,
            v_expiry,
            v_operation
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'reservation_id', v_id,
            'warehouse_id', v_warehouse,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT,
            'expires_at', v_expiry
        );
"""

SQL += r"""

    WHEN 'release', 'consume', 'expire' THEN

        IF v_reservation.status <> 'active' THEN
            RAISE EXCEPTION
                'Reservation already resolved'
                USING ERRCODE = '23505';
        END IF;

        v_warehouse :=
            v_reservation.warehouse_id;

        v_lot :=
            v_reservation.lot_id;

        v_quantity :=
            v_reservation.quantity;

        IF p_action = 'consume' THEN

            PERFORM commerce_inventory.require_warehouse(
                p_org,
                p_actor,
                v_warehouse
            );

            IF v_reservation.expires_at
                <= clock_timestamp()

               OR NOT commerce_inventory.lot_is_eligible(
                   p_org,
                   v_lot
               )
            THEN
                RAISE EXCEPTION
                    'Reservation is no longer consumable'
                    USING ERRCODE = '23505';
            END IF;

            v_value :=
                commerce_inventory.withdrawal_value(
                    p_org,
                    v_warehouse,
                    v_lot,
                    v_quantity,
                    TRUE
                );

            PERFORM commerce_inventory.post_movement(
                p_org,
                v_operation,
                v_warehouse,
                v_lot,
                'consume',
                -v_quantity,
                -v_quantity,
                -v_value
            );

        ELSE

            IF p_action = 'expire'

               AND v_reservation.expires_at
                   > clock_timestamp()
            THEN
                RAISE EXCEPTION
                    'Reservation has not expired'
                    USING ERRCODE = '22023';
            END IF;

            PERFORM commerce_inventory.post_movement(
                p_org,
                v_operation,
                v_warehouse,
                v_lot,
                p_action,
                0,
                -v_quantity,
                0
            );

        END IF;

        UPDATE commerce_inventory.reservations

        SET status = CASE p_action
                WHEN 'release' THEN 'released'
                WHEN 'consume' THEN 'consumed'
                ELSE 'expired'
            END,

            resolved_at = clock_timestamp(),

            resolved_operation_id = v_operation

        WHERE organization_id = p_org
          AND id = v_reservation.id;

        v_result := jsonb_build_object(
            'reservation_id', v_reservation.id,
            'warehouse_id', v_warehouse,
            'lot_id', v_lot,
            'quantity', v_quantity::TEXT,

            'status', CASE p_action
                WHEN 'release' THEN 'released'
                WHEN 'consume' THEN 'consumed'
                ELSE 'expired'
            END
        );
"""

SQL += r"""

    WHEN 'reorder.set' THEN

        PERFORM commerce_inventory.require_warehouse(
            p_org,
            p_actor,
            v_warehouse
        );

        v_item := (p_data ->> 'item_id')::UUID;

        SELECT v.unit_code
        INTO v_unit

        FROM commerce_inventory.inventory_items AS i

        JOIN commerce_catalog.product_variants AS v
          ON v.organization_id = i.organization_id
         AND v.id = i.variant_id

        WHERE i.organization_id = p_org
          AND i.id = v_item;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Inventory item unavailable'
                USING ERRCODE = '22023';
        END IF;

        IF EXISTS (
            SELECT 1

            FROM unnest(
                ARRAY[
                    (p_data ->> 'minimum_quantity')::NUMERIC,
                    (p_data ->> 'reorder_point')::NUMERIC,
                    (p_data ->> 'target_quantity')::NUMERIC
                ]
            ) AS amounts(q)

            WHERE q IS NULL
               OR q IN (
                   'NaN'::NUMERIC,
                   'Infinity'::NUMERIC,
                   '-Infinity'::NUMERIC
               )
               OR q < 0
               OR scale(q) > 6
               OR q >= 100000000000000
               OR (
                   v_unit IN ('EA', 'DOZ')
                   AND q <> trunc(q)
               )
        ) THEN
            RAISE EXCEPTION 'Invalid replenishment quantity'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_inventory.reorder_rules (
            organization_id,
            warehouse_id,
            item_id,
            minimum_quantity,
            reorder_point,
            target_quantity,
            is_active
        )
        VALUES (
            p_org,
            v_warehouse,
            v_item,
            (p_data ->> 'minimum_quantity')::NUMERIC,
            (p_data ->> 'reorder_point')::NUMERIC,
            (p_data ->> 'target_quantity')::NUMERIC,
            COALESCE(
                (p_data ->> 'is_active')::BOOLEAN,
                TRUE
            )
        )

        ON CONFLICT (
            organization_id,
            warehouse_id,
            item_id
        )

        DO UPDATE SET
            minimum_quantity = EXCLUDED.minimum_quantity,
            reorder_point = EXCLUDED.reorder_point,
            target_quantity = EXCLUDED.target_quantity,
            is_active = EXCLUDED.is_active;

        v_result := jsonb_build_object(
            'warehouse_id', v_warehouse,
            'item_id', v_item
        );


    ELSE

        RAISE EXCEPTION 'Unsupported inventory operation'
            USING ERRCODE = '22023';

    END CASE;

    v_result := v_result || jsonb_build_object(
        'operation_id', v_operation,
        'replayed', FALSE
    );

    UPDATE commerce_inventory.inventory_operations

    SET result_payload = v_result

    WHERE organization_id = p_org
      AND id = v_operation;

    RETURN v_result;
END;
$function$;
"""

SQL += r"""
CREATE VIEW commerce_inventory.balance_details
WITH (security_invoker = TRUE)
AS
SELECT
    b.organization_id,
    b.warehouse_id,
    w.branch_id,
    b.lot_id,

    i.id AS item_id,

    i.variant_id,

    v.sku,
    v.unit_code,

    l.lot_code,
    l.expires_on,

    b.on_hand,
    b.reserved,
    b.available,

    b.inventory_value,

    round(
        b.inventory_value
        / NULLIF(b.on_hand, 0),
        6
    ) AS average_unit_cost,

    CASE
        WHEN w.is_active
         AND br.status = 'active'
         AND commerce_inventory.lot_is_eligible(
             b.organization_id,
             b.lot_id
         )
        THEN b.available
        ELSE 0::NUMERIC
    END AS sellable_available,

    b.version,
    b.updated_at

FROM commerce_inventory.stock_balances AS b

JOIN commerce_inventory.warehouses AS w
  ON w.organization_id = b.organization_id
 AND w.id = b.warehouse_id

JOIN tenancy.branches AS br
  ON br.organization_id = w.organization_id
 AND br.id = w.branch_id

JOIN commerce_inventory.inventory_lots AS l
  ON l.organization_id = b.organization_id
 AND l.id = b.lot_id

JOIN commerce_inventory.inventory_items AS i
  ON i.organization_id = l.organization_id
 AND i.id = l.item_id

JOIN commerce_catalog.product_variants AS v
  ON v.organization_id = i.organization_id
 AND v.id = i.variant_id;
"""

SQL += r"""
CREATE VIEW commerce_inventory.reconciliation
WITH (security_invoker = TRUE)
AS

WITH ledger AS (

    SELECT
        organization_id,
        warehouse_id,
        lot_id,

        SUM(quantity_delta) AS on_hand,

        SUM(reserved_delta) AS reserved,

        SUM(value_delta) AS inventory_value

    FROM commerce_inventory.stock_movements

    GROUP BY
        organization_id,
        warehouse_id,
        lot_id

),

reservation_totals AS (

    SELECT
        organization_id,
        warehouse_id,
        lot_id,

        SUM(quantity) AS reserved

    FROM commerce_inventory.reservations

    WHERE status = 'active'

    GROUP BY
        organization_id,
        warehouse_id,
        lot_id

)

SELECT
    b.organization_id,
    b.warehouse_id,
    b.lot_id,

    b.on_hand,

    COALESCE(l.on_hand, 0)
        AS ledger_on_hand,

    b.reserved,

    COALESCE(l.reserved, 0)
        AS ledger_reserved,

    COALESCE(r.reserved, 0)
        AS reservation_total,

    b.inventory_value,

    COALESCE(l.inventory_value, 0)
        AS ledger_value,

    (
        b.on_hand = COALESCE(l.on_hand, 0)

        AND b.reserved = COALESCE(l.reserved, 0)

        AND b.reserved = COALESCE(r.reserved, 0)

        AND b.inventory_value =
            COALESCE(l.inventory_value, 0)

    ) AS is_consistent

FROM commerce_inventory.stock_balances AS b

LEFT JOIN ledger AS l
USING (
    organization_id,
    warehouse_id,
    lot_id
)

LEFT JOIN reservation_totals AS r
USING (
    organization_id,
    warehouse_id,
    lot_id
);
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.customer_read(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_resource TEXT,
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
    v_result JSONB;
BEGIN
    v_permission := CASE

        WHEN p_resource IN (
            'valuation',
            'reconciliation'
        )
        THEN 'inventory.cost.read'

        WHEN p_resource = 'audit'
        THEN 'inventory.audit.read'

        ELSE 'inventory.read'

    END;

    PERFORM commerce_inventory.require_permission(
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
            p_org,
            p_actor,
            p_warehouse,
            FALSE
        );
    END IF;


    CASE p_resource

    WHEN 'warehouses' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.code, x.id
        )
        INTO v_result

        FROM (
            SELECT w.*

            FROM commerce_inventory.warehouses AS w

            WHERE w.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  w.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR w.id = p_warehouse
              )

            ORDER BY w.code, w.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'items' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.sku, x.id
        )
        INTO v_result

        FROM (
            SELECT
                i.id,
                i.variant_id,
                i.tracking_mode,
                v.sku,
                v.unit_code,
                i.created_at

            FROM commerce_inventory.inventory_items AS i

            JOIN commerce_catalog.product_variants AS v
              ON v.organization_id = i.organization_id
             AND v.id = i.variant_id

            WHERE i.organization_id = p_org

            ORDER BY v.sku, i.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'lots' THEN

        SELECT jsonb_agg(
            to_jsonb(x) ORDER BY x.lot_code, x.id
        )
        INTO v_result

        FROM (
            SELECT
                id,
                item_id,
                lot_code,
                manufactured_on,
                expires_on,
                created_at

            FROM commerce_inventory.inventory_lots

            WHERE organization_id = p_org

            ORDER BY lot_code, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'balances', 'valuation' THEN

        SELECT jsonb_agg(
            jsonb_build_object(
                'warehouse_id', x.warehouse_id,
                'branch_id', x.branch_id,
                'item_id', x.item_id,
                'variant_id', x.variant_id,
                'lot_id', x.lot_id,
                'lot_code', x.lot_code,
                'expires_on', x.expires_on,
                'sku', x.sku,
                'unit_code', x.unit_code,
                'on_hand', x.on_hand::TEXT,
                'reserved', x.reserved::TEXT,
                'available', x.available::TEXT,
                'sellable_available',
                    x.sellable_available::TEXT,
                'version', x.version,
                'updated_at', x.updated_at
            )
            ||
            CASE
                WHEN p_resource = 'valuation'
                THEN jsonb_build_object(
                    'inventory_value',
                        x.inventory_value::TEXT,
                    'average_unit_cost',
                        x.average_unit_cost::TEXT
                )
                ELSE '{}'::JSONB
            END

            ORDER BY
                x.warehouse_id,
                x.sku,
                x.lot_id
        )
        INTO v_result

        FROM (
            SELECT d.*

            FROM commerce_inventory.balance_details AS d

            WHERE d.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  d.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR d.warehouse_id = p_warehouse
              )

            ORDER BY
                d.warehouse_id,
                d.sku,
                d.lot_id

            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'movements' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.occurred_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                m.id,
                m.operation_id,
                m.warehouse_id,
                m.lot_id,
                m.movement_type,
                m.quantity_delta::TEXT,
                m.reserved_delta::TEXT,
                m.balance_version,
                m.occurred_at

            FROM commerce_inventory.stock_movements AS m

            JOIN commerce_inventory.warehouses AS w
              ON w.organization_id = m.organization_id
             AND w.id = m.warehouse_id

            WHERE m.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  w.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR m.warehouse_id = p_warehouse
              )

            ORDER BY m.occurred_at DESC, m.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;
"""

SQL += r"""

    WHEN 'reservations' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.created_at DESC, x.id
        )
        INTO v_result

        FROM (
            SELECT
                r.id,
                r.warehouse_id,
                r.lot_id,
                r.created_by,
                r.quantity::TEXT,
                r.status,
                r.created_at,
                r.expires_at,
                r.resolved_at,

                (
                    r.status = 'active'
                    AND r.expires_at <= clock_timestamp()
                ) AS expiry_due

            FROM commerce_inventory.reservations AS r

            JOIN commerce_inventory.warehouses AS w
              ON w.organization_id = r.organization_id
             AND w.id = r.warehouse_id

            WHERE r.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  w.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR r.warehouse_id = p_warehouse
              )

              AND (
                  r.created_by = p_actor

                  OR EXISTS (
                      SELECT 1
                      FROM tenancy.memberships
                      WHERE organization_id = p_org
                        AND principal_id = p_actor
                        AND status = 'active'
                        AND role_code IN (
                            'owner', 'admin', 'manager'
                        )
                  )
              )

            ORDER BY r.created_at DESC, r.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'reorder' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.warehouse_id, x.item_id
        )
        INTO v_result

        FROM (
            SELECT
                r.warehouse_id,
                r.item_id,

                r.minimum_quantity::TEXT,
                r.reorder_point::TEXT,
                r.target_quantity::TEXT,

                r.is_active,

                q.available::TEXT
                    AS sellable_available,

                (
                    r.is_active
                    AND q.available <= r.reorder_point
                ) AS reorder_required,

                CASE
                    WHEN r.is_active
                     AND q.available <= r.reorder_point

                    THEN GREATEST(
                        r.target_quantity - q.available,
                        0
                    )::TEXT

                    ELSE '0'

                END AS suggested_quantity

            FROM commerce_inventory.reorder_rules AS r

            JOIN commerce_inventory.warehouses AS w
              ON w.organization_id = r.organization_id
             AND w.id = r.warehouse_id

            LEFT JOIN LATERAL (
                SELECT COALESCE(
                    SUM(d.sellable_available),
                    0
                ) AS available

                FROM commerce_inventory.balance_details AS d

                WHERE d.organization_id = r.organization_id
                  AND d.warehouse_id = r.warehouse_id
                  AND d.item_id = r.item_id
            ) AS q ON TRUE

            WHERE r.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  w.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR r.warehouse_id = p_warehouse
              )

            ORDER BY r.warehouse_id, r.item_id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'reconciliation' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.warehouse_id, x.lot_id
        )
        INTO v_result

        FROM (
            SELECT
                r.warehouse_id,
                r.lot_id,
                r.on_hand::TEXT,
                r.ledger_on_hand::TEXT,
                r.reserved::TEXT,
                r.ledger_reserved::TEXT,
                r.reservation_total::TEXT,
                r.inventory_value::TEXT,
                r.ledger_value::TEXT,
                r.is_consistent

            FROM commerce_inventory.reconciliation AS r

            JOIN commerce_inventory.warehouses AS w
              ON w.organization_id = r.organization_id
             AND w.id = r.warehouse_id

            WHERE r.organization_id = p_org

              AND commerce_inventory.has_branch_access(
                  p_org,
                  p_actor,
                  w.branch_id
              )

              AND (
                  p_warehouse IS NULL
                  OR r.warehouse_id = p_warehouse
              )

            ORDER BY r.warehouse_id, r.lot_id
            LIMIT p_limit OFFSET p_offset
        ) AS x;


    WHEN 'audit' THEN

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
                operation_type,
                reason,
                occurred_at

            FROM commerce_inventory.inventory_operations

            WHERE organization_id = p_org
              AND result_payload IS NOT NULL

              AND EXISTS (
                  SELECT 1
                  FROM tenancy.memberships
                  WHERE organization_id = p_org
                    AND principal_id = p_actor
                    AND status = 'active'
                    AND branch_scope = 'all'
              )

            ORDER BY occurred_at DESC, id
            LIMIT p_limit OFFSET p_offset
        ) AS x;

    ELSE

        RAISE EXCEPTION 'Unsupported inventory resource'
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
CREATE FUNCTION commerce_inventory.guard_branch_status()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF OLD.status = 'active'
       AND NEW.status = 'inactive'

       AND EXISTS (
           SELECT 1

           FROM commerce_inventory.warehouses AS w

           JOIN commerce_inventory.stock_balances AS b
             ON b.organization_id = w.organization_id
            AND b.warehouse_id = w.id

           WHERE w.organization_id = OLD.organization_id
             AND w.branch_id = OLD.id

             AND (
                 b.on_hand > 0
                 OR b.reserved > 0
             )
       )
    THEN
        RAISE EXCEPTION
            'Branch contains physical inventory'
            USING ERRCODE = '23505';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER inventory_guard_branch_status
BEFORE UPDATE OF status
ON tenancy.branches
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.guard_branch_status();
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.guard_catalog_archive()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF NEW.status <> 'archived'
       OR OLD.status = 'archived'
    THEN
        RETURN NEW;
    END IF;

    IF EXISTS (
        SELECT 1

        FROM commerce_inventory.inventory_items AS i

        JOIN commerce_inventory.inventory_lots AS l
          ON l.organization_id = i.organization_id
         AND l.item_id = i.id

        JOIN commerce_inventory.stock_balances AS b
          ON b.organization_id = l.organization_id
         AND b.lot_id = l.id

        JOIN commerce_catalog.product_variants AS v
          ON v.organization_id = i.organization_id
         AND v.id = i.variant_id

        WHERE i.organization_id = OLD.organization_id

          AND (
              (
                  TG_TABLE_NAME = 'products'
                  AND v.product_id = OLD.id
              )

              OR
              (
                  TG_TABLE_NAME = 'product_variants'
                  AND v.id = OLD.id
              )
          )

          AND (
              b.on_hand > 0
              OR b.reserved > 0
          )
    ) THEN
        RAISE EXCEPTION
            'Catalogue item contains inventory'
            USING ERRCODE = '23505';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER inventory_guard_product_archive
BEFORE UPDATE OF status
ON commerce_catalog.products
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.guard_catalog_archive();


CREATE TRIGGER inventory_guard_variant_archive
BEFORE UPDATE OF status
ON commerce_catalog.product_variants
FOR EACH ROW
EXECUTE FUNCTION
    commerce_inventory.guard_catalog_archive();
"""

SQL += r"""
REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_inventory
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_inventory
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


GRANT EXECUTE ON FUNCTION
    commerce_inventory.customer_command(
        UUID,
        UUID,
        UUID,
        UUID,
        TEXT,
        JSONB,
        UUID
    ),

    commerce_inventory.customer_read(
        UUID,
        UUID,
        UUID,
        TEXT,
        UUID,
        INTEGER,
        INTEGER,
        UUID
    )

TO perodeai_app;
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.expire_due(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_limit INTEGER,
    p_request UUID
)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_reservation UUID;
    v_count INTEGER := 0;
BEGIN
    PERFORM commerce_inventory.require_permission(
        p_actor,
        p_session_version,
        p_org,
        'inventory.reserve',
        p_request
    );

    IF p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 100
    THEN
        RAISE EXCEPTION 'Invalid maintenance batch'
            USING ERRCODE = '22023';
    END IF;

    FOR v_reservation IN

        SELECT r.id

        FROM commerce_inventory.reservations AS r

        JOIN commerce_inventory.warehouses AS w
          ON w.organization_id = r.organization_id
         AND w.id = r.warehouse_id

        WHERE r.organization_id = p_org
          AND r.status = 'active'
          AND r.expires_at <= clock_timestamp()

          AND commerce_inventory.has_branch_access(
              p_org,
              p_actor,
              w.branch_id
          )

        ORDER BY r.expires_at, r.id

        LIMIT p_limit

    LOOP

        PERFORM commerce_inventory.customer_command(
            p_actor,
            p_session_version,
            p_org,
            gen_random_uuid(),
            'expire',
            jsonb_build_object(
                'reservation_id', v_reservation
            ),
            p_request
        );

        v_count := v_count + 1;

    END LOOP;

    RETURN v_count;
END;
$function$;


REVOKE ALL ON FUNCTION
    commerce_inventory.expire_due(
        UUID, UUID, UUID, INTEGER, UUID
    )
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


GRANT EXECUTE ON FUNCTION
    commerce_inventory.expire_due(
        UUID, UUID, UUID, INTEGER, UUID
    )
TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0001_inventory_foundation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
