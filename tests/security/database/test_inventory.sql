BEGIN;

DO $test$
DECLARE
    v_table TEXT;
    v_privilege TEXT;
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
        IF NOT EXISTS (
            SELECT 1

            FROM pg_class

            WHERE oid = to_regclass(
                'commerce_inventory.' || v_table
            )

              AND relrowsecurity
              AND relforcerowsecurity
        ) THEN
            RAISE EXCEPTION
                'Inventory RLS missing: %',
                v_table;
        END IF;

        FOREACH v_privilege IN ARRAY ARRAY[
            'SELECT',
            'INSERT',
            'UPDATE',
            'DELETE',
            'TRUNCATE'
        ]
        LOOP
            IF has_table_privilege(
                'perodeai_app',
                'commerce_inventory.' || v_table,
                v_privilege
            ) OR has_table_privilege(
                'perodeai_tenant_operator',
                'commerce_inventory.' || v_table,
                v_privilege
            ) THEN
                RAISE EXCEPTION
                    'Excessive inventory privilege';
            END IF;
        END LOOP;
    END LOOP;

    RAISE NOTICE
        'PASS: Inventory RLS and table privileges';


    IF (
        SELECT COUNT(*)

        FROM tenancy.role_permissions

        WHERE permission_code LIKE 'inventory.%'
    ) <> 34 THEN
        RAISE EXCEPTION 'Incorrect inventory permissions';
    END IF;

    RAISE NOTICE
        'PASS: Inventory permission seed';


    IF has_function_privilege(
        'perodeai_app',

        'commerce_inventory.post_movement(uuid,uuid,uuid,uuid,text,numeric,numeric,numeric)',

        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Direct stock posting exposed';
    END IF;

    RAISE NOTICE
        'PASS: Internal stock posting restricted';


    IF has_table_privilege(
        'perodeai_app',
        'commerce_inventory.balance_details',
        'SELECT'
    ) THEN
        RAISE EXCEPTION 'Private valuation view exposed';
    END IF;

    RAISE NOTICE
        'PASS: Inventory valuation view restricted';


    IF EXISTS (
        SELECT 1
        FROM commerce_inventory.reconciliation
        WHERE NOT is_consistent
    ) THEN
        RAISE EXCEPTION
            'Existing inventory reconciliation failed';
    END IF;

    RAISE NOTICE
        'PASS: Existing inventory reconciliation';

END;
$test$;


SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    BEGIN
        PERFORM commerce_inventory.customer_command(
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            'receipt',
            '{}'::JSONB,
            gen_random_uuid()
        );

        RAISE EXCEPTION
            'Invalid inventory actor accepted';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Invalid inventory actor rejected';
    END;
END;
$test$;

RESET ROLE;

DO $test$
DECLARE
    v_org UUID := gen_random_uuid();
    v_actor UUID := gen_random_uuid();
    v_branch UUID := gen_random_uuid();
    v_product UUID := gen_random_uuid();
    v_variant UUID := gen_random_uuid();

    v_item UUID;
    v_lot UUID;
    v_warehouse UUID;
    v_operation UUID;
    v_movement UUID;
BEGIN
    PERFORM identity.register_principal(v_actor);

    PERFORM tenancy.onboard_organization(
        v_org,
        v_actor,
        'inventory-test-' || v_org::TEXT,
        'Inventory Security Test',
        'retail',
        'TZS',
        'Africa/Dar_es_Salaam',
        v_branch,
        'Main'
    );

    INSERT INTO commerce_catalog.products (
        id,
        organization_id,
        name
    )
    VALUES (
        v_product,
        v_org,
        'Inventory Test Product'
    );

    INSERT INTO commerce_catalog.product_variants (
        id,
        organization_id,
        product_id,
        sku
    )
    VALUES (
        v_variant,
        v_org,
        v_product,
        'INVENTORY-TEST'
    );

    INSERT INTO commerce_inventory.inventory_items (
        organization_id,
        variant_id
    )
    VALUES (
        v_org,
        v_variant
    )
    RETURNING id INTO v_item;

    INSERT INTO commerce_inventory.inventory_lots (
        organization_id,
        item_id,
        lot_code
    )
    VALUES (
        v_org,
        v_item,
        'DEFAULT'
    )
    RETURNING id INTO v_lot;

    INSERT INTO commerce_inventory.warehouses (
        organization_id,
        branch_id,
        code,
        name
    )
    VALUES (
        v_org,
        v_branch,
        'TEST',
        'Test Warehouse'
    )
    RETURNING id INTO v_warehouse;

    INSERT INTO commerce_inventory.inventory_operations (
        organization_id,
        actor_principal_id,
        idempotency_key,
        operation_type,
        request_payload
    )
    VALUES (
        v_org,
        v_actor,
        gen_random_uuid(),
        'receipt',
        '{}'::JSONB
    )
    RETURNING id INTO v_operation;

    PERFORM commerce_inventory.post_movement(
        v_org,
        v_operation,
        v_warehouse,
        v_lot,
        'receipt',
        10,
        0,
        120000
    );

    UPDATE commerce_inventory.inventory_operations
    SET result_payload = '{}'::JSONB
    WHERE id = v_operation;

    SELECT id
    INTO v_movement

    FROM commerce_inventory.stock_movements

    WHERE operation_id = v_operation;

    BEGIN
        UPDATE commerce_inventory.stock_movements
        SET quantity_delta = 99
        WHERE id = v_movement;

        RAISE EXCEPTION 'Stock ledger was mutable';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Ledger update rejected';
    END;

    BEGIN
        DELETE FROM commerce_inventory.stock_movements
        WHERE id = v_movement;

        RAISE EXCEPTION 'Stock ledger was deletable';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Ledger deletion rejected';
    END;

    BEGIN
        PERFORM commerce_inventory.post_movement(
            v_org,
            v_operation,
            v_warehouse,
            v_lot,
            'issue',
            -11,
            0,
            -120000
        );

        RAISE EXCEPTION 'Negative stock accepted';

    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE
                'PASS: Negative stock rejected';
    END;

    BEGIN
        UPDATE tenancy.branches
        SET status = 'inactive'
        WHERE id = v_branch;

        RAISE EXCEPTION
            'Stock-bearing branch was deactivated';

    EXCEPTION
        WHEN unique_violation THEN
            RAISE NOTICE
                'PASS: Stock-bearing branch protected';
    END;

    IF EXISTS (
        SELECT 1
        FROM commerce_inventory.reconciliation
        WHERE organization_id = v_org
          AND NOT is_consistent
    ) THEN
        RAISE EXCEPTION 'Ledger reconciliation failed';
    END IF;

    RAISE NOTICE
        'PASS: Transactional stock reconciliation';

    RAISE NOTICE
        'ALL INVENTORY DATABASE TESTS PASSED';

END;
$test$;

ROLLBACK;