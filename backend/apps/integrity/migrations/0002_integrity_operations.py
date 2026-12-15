from django.db import migrations

SQL = r"""
CREATE FUNCTION commerce_sales.bind_reservation()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_reservation
        commerce_inventory.reservations%ROWTYPE;

    v_sale commerce_sales.sales%ROWTYPE;
BEGIN
    IF NEW.reservation_id IS NULL THEN
        RETURN NEW;
    END IF;

    SELECT *
    INTO STRICT v_sale
    FROM commerce_sales.sales
    WHERE organization_id = NEW.organization_id
      AND id = NEW.sale_id;

    SELECT *
    INTO v_reservation
    FROM commerce_inventory.reservations
    WHERE organization_id = NEW.organization_id
      AND id = NEW.reservation_id
    FOR UPDATE;

    IF NOT FOUND
       OR v_reservation.status <> 'active'
       OR v_reservation.expires_at <= clock_timestamp()
       OR v_reservation.warehouse_id <> v_sale.warehouse_id
       OR v_reservation.lot_id <> NEW.lot_id
       OR v_reservation.quantity <> NEW.quantity
    THEN
        RAISE EXCEPTION 'Reservation unavailable'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO commerce_sales.reservation_bindings (
        organization_id,
        sale_id,
        sale_line_id,
        reservation_id
    )
    VALUES (
        NEW.organization_id,
        NEW.sale_id,
        NEW.id,
        NEW.reservation_id
    );

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sale_line_bind_reservation
AFTER INSERT
ON commerce_sales.sale_lines
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.bind_reservation();
"""

SQL += r"""
CREATE FUNCTION commerce_sales.guard_bound_line()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF ROW(
        NEW.organization_id,
        NEW.sale_id,
        NEW.lot_id,
        NEW.quantity,
        NEW.reservation_id
    )
    IS DISTINCT FROM ROW(
        OLD.organization_id,
        OLD.sale_id,
        OLD.lot_id,
        OLD.quantity,
        OLD.reservation_id
    )
    THEN
        RAISE EXCEPTION
            'Sale line allocation identity is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sale_line_allocation_guard
BEFORE UPDATE OF
    organization_id,
    sale_id,
    lot_id,
    quantity,
    reservation_id
ON commerce_sales.sale_lines
FOR EACH ROW
EXECUTE FUNCTION commerce_sales.guard_bound_line();
"""

SQL += r"""
CREATE FUNCTION commerce_sales.guard_reservation_resolution()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_binding
        commerce_sales.reservation_bindings%ROWTYPE;

    v_operation
        commerce_inventory.inventory_operations%ROWTYPE;

    v_bound BOOLEAN;
BEGIN
    IF OLD.status <> 'active' THEN
        IF NEW.status IS DISTINCT FROM OLD.status THEN
            RAISE EXCEPTION
                'Resolved reservation is immutable'
                USING ERRCODE = '55000';
        END IF;

        RETURN NEW;
    END IF;

    IF NEW.status = 'active' THEN
        RETURN NEW;
    END IF;

    SELECT *
    INTO v_binding
    FROM commerce_sales.reservation_bindings
    WHERE organization_id = OLD.organization_id
      AND reservation_id = OLD.id
      AND status = 'active'
    FOR UPDATE;

    v_bound := FOUND;

    SELECT *
    INTO STRICT v_operation
    FROM commerce_inventory.inventory_operations
    WHERE organization_id = NEW.organization_id
      AND id = NEW.resolved_operation_id;

    IF NOT v_bound THEN

        IF v_operation.operation_type = 'sale.consume' THEN
            RAISE EXCEPTION
                'Sale has no active reservation binding'
                USING ERRCODE = '23505';
        END IF;

        RETURN NEW;

    END IF;


    IF NEW.status = 'released' THEN

        RAISE EXCEPTION
            'Cancel the associated sale before releasing stock'
            USING ERRCODE = '23505';


    ELSIF NEW.status = 'consumed' THEN

        IF v_operation.operation_type <> 'sale.consume'
           OR (
               v_operation.request_payload ->> 'sale_id'
           ) IS DISTINCT FROM v_binding.sale_id::TEXT

           OR (
               v_operation.request_payload
                   ->> 'sale_line_id'
           ) IS DISTINCT FROM v_binding.sale_line_id::TEXT

           OR NOT EXISTS (
               SELECT 1

               FROM commerce_sales.sales AS s

               WHERE s.organization_id =
                   v_binding.organization_id

                 AND s.id = v_binding.sale_id

                 AND s.status = 'confirmed'
           )
        THEN
            RAISE EXCEPTION
                'Reservation belongs to another sale'
                USING ERRCODE = '23505';
        END IF;


    ELSIF NEW.status = 'expired' THEN

        IF NEW.expires_at > clock_timestamp()
           OR v_operation.operation_type <> 'expire'
        THEN
            RAISE EXCEPTION
                'Invalid reservation expiration'
                USING ERRCODE = '23505';
        END IF;

    END IF;

    UPDATE commerce_sales.reservation_bindings

    SET
        status = NEW.status,
        closed_at = clock_timestamp()

    WHERE organization_id = v_binding.organization_id
      AND sale_id = v_binding.sale_id
      AND sale_line_id = v_binding.sale_line_id;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER reservation_binding_resolution
BEFORE UPDATE OF status
ON commerce_inventory.reservations
FOR EACH ROW
EXECUTE FUNCTION
    commerce_sales.guard_reservation_resolution();
"""

SQL += r"""
CREATE FUNCTION commerce_sales.close_cancelled_bindings()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF NEW.status = 'cancelled'
       AND OLD.status <> 'cancelled'
    THEN

        UPDATE commerce_sales.reservation_bindings

        SET
            status = 'cancelled',
            closed_at = clock_timestamp()

        WHERE organization_id = NEW.organization_id
          AND sale_id = NEW.id
          AND status = 'active';

    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER sale_cancellation_binding_release
AFTER UPDATE OF status
ON commerce_sales.sales
FOR EACH ROW
EXECUTE FUNCTION
    commerce_sales.close_cancelled_bindings();
"""

SQL += r"""
CREATE FUNCTION commerce_inventory.reverse_operation(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_key UUID,
    p_original UUID,
    p_reason TEXT,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_original
        commerce_inventory.inventory_operations%ROWTYPE;

    v_existing
        commerce_inventory.inventory_operations%ROWTYPE;

    v_movement
        commerce_inventory.stock_movements%ROWTYPE;

    v_balance
        commerce_inventory.stock_balances%ROWTYPE;

    v_operation UUID;
    v_data JSONB;
    v_result JSONB;
BEGIN
    PERFORM commerce_inventory.require_permission(
        p_actor,
        p_session_version,
        p_org,
        'inventory.adjust',
        p_request
    );

    IF p_key IS NULL
       OR p_original IS NULL
       OR p_reason IS NULL
       OR char_length(btrim(p_reason))
            NOT BETWEEN 1 AND 1000
    THEN
        RAISE EXCEPTION 'Invalid reversal request'
            USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_original

    FROM commerce_inventory.inventory_operations

    WHERE organization_id = p_org
      AND id = p_original;

    IF NOT FOUND
       OR v_original.result_payload IS NULL
       OR v_original.operation_type NOT IN (
           'receipt', 'issue', 'adjustment'
       )
    THEN
        RAISE EXCEPTION 'Operation is not reversible'
            USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO STRICT v_movement
    FROM commerce_inventory.stock_movements
    WHERE organization_id = p_org
      AND operation_id = p_original;

    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        v_movement.warehouse_id,
        FALSE
    );

    v_data := jsonb_build_object(
        'original_operation_id', p_original,
        'reason', btrim(p_reason)
    );

    SELECT *
    INTO v_existing

    FROM commerce_inventory.inventory_operations

    WHERE organization_id = p_org
      AND actor_principal_id = p_actor
      AND idempotency_key = p_key

    FOR UPDATE;

    IF FOUND THEN

        IF v_existing.operation_type
                <> 'correction.reverse'

           OR v_existing.request_payload
                IS DISTINCT FROM v_data

           OR v_existing.result_payload IS NULL
        THEN
            RAISE EXCEPTION 'Idempotency conflict'
                USING ERRCODE = '23505';
        END IF;

        RETURN v_existing.result_payload
            || jsonb_build_object('replayed', TRUE);

    END IF;


    PERFORM commerce_inventory.require_warehouse(
        p_org,
        p_actor,
        v_movement.warehouse_id
    );


    IF EXISTS (
        SELECT 1

        FROM commerce_inventory.operation_reversals

        WHERE organization_id = p_org
          AND original_operation_id = p_original
    ) THEN
        RAISE EXCEPTION 'Operation already reversed'
            USING ERRCODE = '23505';
    END IF;


    IF v_movement.reserved_delta <> 0
       OR v_movement.quantity_delta = 0
       OR v_movement.movement_type NOT IN (
           'receipt',
           'issue',
           'adjustment_in',
           'adjustment_out'
       )
    THEN
        RAISE EXCEPTION 'Unsupported reversal movement'
            USING ERRCODE = '22023';
    END IF;


    SELECT *
    INTO STRICT v_balance

    FROM commerce_inventory.stock_balances

    WHERE organization_id = p_org
      AND warehouse_id = v_movement.warehouse_id
      AND lot_id = v_movement.lot_id

    FOR UPDATE;

    IF v_balance.version
        <> v_movement.balance_version
    THEN
        RAISE EXCEPTION
            'Subsequent inventory movements exist'
            USING ERRCODE = '23505';
    END IF;


    IF v_movement.quantity_delta < 0
       AND EXISTS (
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

           WHERE l.organization_id = p_org
             AND l.id = v_movement.lot_id

             AND (
                 p.status = 'archived'
                 OR v.status = 'archived'
             )
       )
    THEN
        RAISE EXCEPTION 'Archived merchandise'
            USING ERRCODE = '23505';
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
        'correction.reverse',
        v_data,
        btrim(p_reason)
    )
    RETURNING id INTO v_operation;


    PERFORM commerce_inventory.post_movement(
        p_org,
        v_operation,
        v_movement.warehouse_id,
        v_movement.lot_id,

        CASE
            WHEN v_movement.quantity_delta > 0
            THEN 'adjustment_out'
            ELSE 'adjustment_in'
        END,

        -v_movement.quantity_delta,
        0,
        -v_movement.value_delta
    );


    INSERT INTO commerce_inventory.operation_reversals (
        organization_id,
        original_operation_id,
        reversal_operation_id
    )
    VALUES (
        p_org,
        p_original,
        v_operation
    );


    v_result := jsonb_build_object(
        'operation_id', v_operation,
        'original_operation_id', p_original,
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
CREATE FUNCTION operations.emit_commercial_event()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_domain TEXT;
    v_type TEXT;
BEGIN
    IF TG_TABLE_SCHEMA = 'commerce_inventory'
       AND TG_TABLE_NAME = 'inventory_operations'
    THEN

        IF OLD.result_payload IS NOT NULL
           OR NEW.result_payload IS NULL
        THEN
            RETURN NEW;
        END IF;

        v_domain := 'inventory';
        v_type := NEW.operation_type;


    ELSIF TG_TABLE_SCHEMA = 'commerce_sales'
       AND TG_TABLE_NAME = 'sale_commands'
    THEN

        IF OLD.result_payload IS NOT NULL
           OR NEW.result_payload IS NULL
        THEN
            RETURN NEW;
        END IF;

        v_domain := 'sales';
        v_type := NEW.action;


    ELSIF TG_TABLE_SCHEMA = 'governance'
       AND TG_TABLE_NAME = 'catalog_events'
    THEN

        v_domain := 'catalogue';
        v_type := NEW.event;

    ELSE

        RAISE EXCEPTION 'Unsupported event source';

    END IF;


    INSERT INTO operations.commercial_outbox (
        organization_id,
        source_domain,
        source_id,
        event_type
    )
    VALUES (
        NEW.organization_id,
        v_domain,
        NEW.id::TEXT,
        v_type
    );

    RETURN NEW;
END;
$function$;


CREATE TRIGGER inventory_commercial_outbox
AFTER UPDATE OF result_payload
ON commerce_inventory.inventory_operations
FOR EACH ROW
EXECUTE FUNCTION
    operations.emit_commercial_event();


CREATE TRIGGER sales_commercial_outbox
AFTER UPDATE OF result_payload
ON commerce_sales.sale_commands
FOR EACH ROW
EXECUTE FUNCTION
    operations.emit_commercial_event();


CREATE TRIGGER catalogue_commercial_outbox
AFTER INSERT
ON governance.catalog_events
FOR EACH ROW
EXECUTE FUNCTION
    operations.emit_commercial_event();
"""

SQL += r"""
CREATE FUNCTION operations.guard_outbox()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION
            'Commercial outbox history is immutable'
            USING ERRCODE = '55000';
    END IF;

    IF OLD.status = 'processed'
       OR ROW(
           NEW.id,
           NEW.organization_id,
           NEW.source_domain,
           NEW.source_id,
           NEW.event_type,
           NEW.schema_version,
           NEW.occurred_at
       )
       IS DISTINCT FROM ROW(
           OLD.id,
           OLD.organization_id,
           OLD.source_domain,
           OLD.source_id,
           OLD.event_type,
           OLD.schema_version,
           OLD.occurred_at
       )
    THEN
        RAISE EXCEPTION 'Event history is immutable'
            USING ERRCODE = '55000';
    END IF;

    RETURN NEW;
END;
$function$;


CREATE TRIGGER commercial_outbox_guard
BEFORE UPDATE OR DELETE
ON operations.commercial_outbox
FOR EACH ROW
EXECUTE FUNCTION operations.guard_outbox();
"""

SQL += r"""
CREATE FUNCTION operations.record_worker_activity(
    p_task TEXT,
    p_success BOOLEAN
)
RETURNS VOID
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
    INSERT INTO operations.worker_activity (
        task_name,
        successful_units,
        last_poll_at,
        last_success_at
    )
    VALUES (
        p_task,
        CASE WHEN p_success THEN 1 ELSE 0 END,
        clock_timestamp(),
        CASE
            WHEN p_success THEN clock_timestamp()
            ELSE NULL
        END
    )
    ON CONFLICT (task_name)
    DO UPDATE SET
        successful_units =
            operations.worker_activity.successful_units
            + EXCLUDED.successful_units,

        last_poll_at = EXCLUDED.last_poll_at,

        last_success_at = COALESCE(
            EXCLUDED.last_success_at,
            operations.worker_activity.last_success_at
        );
$function$;
"""

SQL += r"""
CREATE FUNCTION operations.process_outbox_one()
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_event operations.commercial_outbox%ROWTYPE;
    v_state TEXT;
BEGIN
    SELECT *
    INTO v_event

    FROM operations.commercial_outbox

    WHERE status = 'pending'
      AND available_at <= clock_timestamp()

    ORDER BY available_at, occurred_at, id

    LIMIT 1
    FOR UPDATE SKIP LOCKED;

    IF NOT FOUND THEN

        PERFORM operations.record_worker_activity(
            'outbox', FALSE
        );

        RETURN 'idle';

    END IF;


    BEGIN

        INSERT INTO operations.commercial_event_receipts (
            event_id
        )
        VALUES (v_event.id)

        ON CONFLICT DO NOTHING;

        IF FOUND THEN

            INSERT INTO operations.commercial_event_counts (
                organization_id,
                event_day,
                source_domain,
                event_type,
                event_count
            )
            VALUES (
                v_event.organization_id,

                (
                    v_event.occurred_at
                    AT TIME ZONE 'UTC'
                )::DATE,

                v_event.source_domain,
                v_event.event_type,
                1
            )

            ON CONFLICT (
                organization_id,
                event_day,
                source_domain,
                event_type
            )

            DO UPDATE SET event_count =
                operations.commercial_event_counts.event_count
                + 1;

        END IF;


        UPDATE operations.commercial_outbox

        SET
            status = 'processed',
            processed_at = clock_timestamp(),
            last_error_state = NULL

        WHERE id = v_event.id;

        PERFORM operations.record_worker_activity(
            'outbox', TRUE
        );

        RETURN 'processed';


    EXCEPTION
        WHEN OTHERS THEN

            GET STACKED DIAGNOSTICS
                v_state = RETURNED_SQLSTATE;

            UPDATE operations.commercial_outbox

            SET
                attempts = attempts + 1,

                status = CASE
                    WHEN attempts + 1 >= 5
                    THEN 'dead'
                    ELSE 'pending'
                END,

                available_at = clock_timestamp()
                    + make_interval(
                        secs => LEAST(
                            300,
                            5 * (
                                1 << LEAST(attempts, 6)
                            )
                        )
                    ),

                last_error_state = v_state

            WHERE id = v_event.id;

            PERFORM operations.record_worker_activity(
                'outbox', FALSE
            );

            IF v_event.attempts + 1 >= 5 THEN
                RETURN 'dead';
            END IF;

            RETURN 'retry_scheduled';

    END;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION operations.requeue_dead_event(
    p_event UUID,
    p_reason TEXT
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF p_reason IS NULL
       OR char_length(btrim(p_reason))
            NOT BETWEEN 1 AND 1000
    THEN
        RAISE EXCEPTION 'Recovery reason required'
            USING ERRCODE = '22023';
    END IF;

    UPDATE operations.commercial_outbox

    SET
        status = 'pending',
        attempts = 0,
        available_at = clock_timestamp(),
        last_error_state = NULL

    WHERE id = p_event
      AND status = 'dead';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Dead event unavailable'
            USING ERRCODE = '23505';
    END IF;

    INSERT INTO operations.outbox_requeues (
        event_id,
        reason
    )
    VALUES (
        p_event,
        btrim(p_reason)
    );
END;
$function$;
"""

SQL += r"""
CREATE INDEX reservations_global_expiry_idx
ON commerce_inventory.reservations (
    expires_at,
    organization_id,
    id
)
WHERE status = 'active';


CREATE FUNCTION operations.expire_reservation_one()
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_org UUID;

    v_reservation
        commerce_inventory.reservations%ROWTYPE;

    v_operation UUID;

    v_system_actor CONSTANT UUID :=
        '00000000-0000-4000-8000-000000000010';
BEGIN
    -- Acquire the organization lock first.
    -- This is the same initial lock order as
    -- the customer-facing command engine.

    SELECT o.id
    INTO v_org

    FROM tenancy.organizations AS o

    WHERE EXISTS (
        SELECT 1

        FROM commerce_inventory.reservations AS r

        WHERE r.organization_id = o.id
          AND r.status = 'active'
          AND r.expires_at <= clock_timestamp()
    )

    ORDER BY o.id

    LIMIT 1
    FOR UPDATE OF o SKIP LOCKED;

    IF NOT FOUND THEN

        PERFORM operations.record_worker_activity(
            'reservation_expiry', FALSE
        );

        RETURN 'idle';

    END IF;


    SELECT *
    INTO v_reservation

    FROM commerce_inventory.reservations

    WHERE organization_id = v_org
      AND status = 'active'
      AND expires_at <= clock_timestamp()

    ORDER BY expires_at, id

    LIMIT 1
    FOR UPDATE SKIP LOCKED;

    IF NOT FOUND THEN

        PERFORM operations.record_worker_activity(
            'reservation_expiry', FALSE
        );

        RETURN 'idle';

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
        v_org,
        v_system_actor,
        gen_random_uuid(),
        gen_random_uuid(),
        'expire',

        jsonb_build_object(
            'reservation_id', v_reservation.id,
            'source', 'reservation_expiry_worker'
        ),

        'Automatic reservation expiration'
    )
    RETURNING id INTO v_operation;


    PERFORM commerce_inventory.post_movement(
        v_org,
        v_operation,
        v_reservation.warehouse_id,
        v_reservation.lot_id,
        'expire',
        0,
        -v_reservation.quantity,
        0
    );


    UPDATE commerce_inventory.reservations

    SET
        status = 'expired',
        resolved_at = clock_timestamp(),
        resolved_operation_id = v_operation

    WHERE organization_id = v_org
      AND id = v_reservation.id;


    UPDATE commerce_inventory.inventory_operations

    SET result_payload = jsonb_build_object(
        'reservation_id', v_reservation.id,
        'status', 'expired'
    )

    WHERE organization_id = v_org
      AND id = v_operation;


    PERFORM operations.record_worker_activity(
        'reservation_expiry', TRUE
    );

    RETURN 'expired';
END;
$function$;
"""

SQL += r"""
REVOKE ALL ON FUNCTION
    commerce_sales.bind_reservation(),
    commerce_sales.guard_bound_line(),
    commerce_sales.guard_reservation_resolution(),
    commerce_sales.close_cancelled_bindings(),
    operations.emit_commercial_event(),
    operations.guard_outbox(),
    operations.record_worker_activity(TEXT, BOOLEAN),
    operations.process_outbox_one(),
    operations.expire_reservation_one(),
    operations.requeue_dead_event(UUID, TEXT),
    commerce_inventory.reverse_operation(
        UUID, UUID, UUID, UUID, UUID, TEXT, UUID
    )

FROM PUBLIC,
     perodeai_app,
     perodeai_tenant_operator,
     perodeai_worker;


GRANT EXECUTE ON FUNCTION
    operations.process_outbox_one(),
    operations.expire_reservation_one()

TO perodeai_worker;


GRANT EXECUTE ON FUNCTION
    commerce_inventory.reverse_operation(
        UUID, UUID, UUID, UUID, UUID, TEXT, UUID
    )

TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("integrity", "0001_integrity_foundation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
