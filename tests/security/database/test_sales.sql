BEGIN;

DO $test$
DECLARE
    v_table TEXT;
    v_role TEXT;
    v_privilege TEXT;
    routine TEXT;
BEGIN
    IF has_function_privilege('perodeai_app','platform.shop_public_base(text,text,jsonb)','EXECUTE')
        OR has_function_privilege('perodeai_tenant_operator','platform.shop_public_base(text,text,jsonb)','EXECUTE')
        OR has_function_privilege('perodeai_worker','platform.shop_public_base(text,text,jsonb)','EXECUTE') THEN
        RAISE EXCEPTION 'Old storefront routine still accessible';
    END IF;
    FOREACH v_role IN ARRAY ARRAY['perodeai_app','perodeai_worker','perodeai_tenant_operator'] LOOP
        IF has_table_privilege(v_role,'analytics.review_decisions','SELECT, INSERT, UPDATE, DELETE, TRUNCATE') THEN
            RAISE EXCEPTION 'Private review decisions exposed to %',v_role;
        END IF;
        IF has_function_privilege(v_role,'analytics.sku_days(uuid,uuid,uuid,text,date)','EXECUTE') THEN
            RAISE EXCEPTION 'Private forecast history exposed to %',v_role;
        END IF;
        IF has_function_privilege(v_role,
                'platform.activate_product(uuid,uuid,uuid,uuid,platform.catalogue_requests)','EXECUTE')
           OR has_table_privilege(v_role,'platform.catalogue_requests','SELECT, INSERT, UPDATE, DELETE, TRUNCATE') THEN
            RAISE EXCEPTION 'Private catalogue setup exposed to %',v_role;
        END IF;
    END LOOP;
    FOREACH routine IN ARRAY ARRAY[
        'platform.catalog_below(text,jsonb,numeric,text)',
        'analytics.products_below(uuid,uuid,uuid,uuid,text,numeric,text)',
        'analytics.journey_review(uuid,uuid,uuid,uuid,integer)',
        'analytics.record_signals(uuid,uuid,uuid,uuid,uuid,jsonb)',
        'analytics.review_queue(uuid,uuid,uuid,uuid,text,text,integer)',
        'analytics.classify_review(uuid,uuid,uuid,uuid,uuid,uuid,integer,text)',
        'analytics.channel_features(uuid,uuid,uuid,uuid)',
        'analytics.planning_features(uuid,uuid,uuid,uuid)',
        'analytics.sku_history(uuid,uuid,uuid,uuid,text,uuid,uuid)',
        'analytics.day_review(uuid,uuid,uuid,uuid,date,uuid,integer)',
        'platform.receiving_lookup(uuid,uuid,uuid,uuid,text,text,integer,uuid)',
        'platform.receiving_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
        'platform.sku_match(uuid,uuid,uuid,uuid,text)',
        'platform.catalogue_queue(uuid,uuid,uuid,uuid,text,text,integer)',
        'platform.product_request_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
        'platform.branch_stock_read(uuid,uuid,uuid,uuid,text,uuid,text,integer)',
        'platform.branch_stock_command(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
        'platform.catalogue_review(uuid,uuid,uuid,uuid,text,integer)',
        'platform.catalogue_edit(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
        'platform.stock_history(uuid,uuid,uuid,uuid,text,integer)',
        'platform.shop_public(text,text,jsonb)',
        'platform.reviewed_sale(uuid,uuid,uuid,uuid,uuid,text,jsonb)',
        'platform.counter_options(uuid,uuid,uuid,uuid,uuid,text)',
        'platform.counter_receipts(uuid,uuid,uuid,uuid,uuid,integer)',
        'platform.counter_customers(uuid,uuid,uuid,uuid,text,integer)'
    ] LOOP
        IF NOT has_function_privilege('perodeai_app',routine,'EXECUTE')
           OR has_function_privilege('perodeai_worker',routine,'EXECUTE')
           OR has_function_privilege('perodeai_tenant_operator',routine,'EXECUTE')
           OR NOT EXISTS (SELECT FROM pg_proc WHERE oid=routine::regprocedure
               AND prosecdef AND proowner='perodeai_owner'::regrole
               AND 'search_path=pg_catalog, pg_temp'=ANY(proconfig)) THEN
            RAISE EXCEPTION 'Unexpected counter authority %',routine;
        END IF;
    END LOOP;

    FOREACH v_table IN ARRAY ARRAY[
        'platform.catalogue_requests',
        'platform.retail_commands',
        'commerce_sales.receipt_counters',
        'commerce_sales.sales',
        'commerce_sales.sale_lines',
        'commerce_sales.sale_returns',
        'commerce_sales.payment_entries',
        'commerce_sales.sale_commands',
        'commerce_sales.sale_events',
        'commerce_crm.customers'
    ]
    LOOP

        IF NOT EXISTS (
            SELECT 1

            FROM pg_class

            WHERE oid = to_regclass(v_table)
              AND relrowsecurity
              AND relforcerowsecurity
        ) THEN
            RAISE EXCEPTION
                'Missing sales RLS: %',
                v_table;
        END IF;

        FOREACH v_role IN ARRAY ARRAY[
            'perodeai_app',
            'perodeai_tenant_operator'
        ]
        LOOP

            FOREACH v_privilege IN ARRAY ARRAY[
                'SELECT',
                'INSERT',
                'UPDATE',
                'DELETE',
                'TRUNCATE'
            ]
            LOOP

                IF has_table_privilege(
                    v_role,
                    v_table,
                    v_privilege
                ) THEN
                    RAISE EXCEPTION
                        'Excessive privilege: % % %',
                        v_role,
                        v_table,
                        v_privilege;
                END IF;

            END LOOP;

        END LOOP;

    END LOOP;

    RAISE NOTICE
        'PASS: Sales tables and forced RLS';


    IF (
        SELECT COUNT(*)
        FROM tenancy.role_permissions
        WHERE permission_code LIKE 'sales.%'
    ) <> 29 THEN
        RAISE EXCEPTION
            'Incorrect sales permission mappings';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM tenancy.role_permissions
        WHERE role_code = 'staff'
          AND permission_code IN (
              'sales.discount',
              'sales.return',
              'sales.refund',
              'sales.cost',
              'sales.audit'
          )
    ) THEN
        RAISE EXCEPTION
            'Staff sales authority exceeds policy';
    END IF;

    RAISE NOTICE
        'PASS: Sales authorization hierarchy';


    IF has_table_privilege(
        'perodeai_app',
        'commerce_sales.sale_position',
        'SELECT'
    ) THEN
        RAISE EXCEPTION
            'Private financial view exposed';
    END IF;

    IF has_function_privilege(
        'perodeai_app',
        'commerce_sales.post_inventory(uuid,uuid,text,uuid,uuid,uuid,uuid,uuid,numeric,uuid,text,numeric)',
        'EXECUTE'
    ) OR has_function_privilege(
        'perodeai_app',
        'commerce_sales.record_tender(uuid,uuid,uuid,text,jsonb)',
        'EXECUTE'
    ) THEN
        RAISE EXCEPTION
            'Internal sales operation exposed';
    END IF;

    RAISE NOTICE
        'PASS: Restricted commercial primitives';


    IF EXISTS (
        SELECT 1

        FROM commerce_sales.reconciliation

        WHERE NOT is_consistent
    ) THEN
        RAISE EXCEPTION
            'Existing sales reconciliation failed';
    END IF;

    RAISE NOTICE
        'PASS: Existing sales reconciliation';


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

        PERFORM commerce_sales.customer_command(
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            'draft.create',
            '{}'::JSONB,
            gen_random_uuid()
        );

        RAISE EXCEPTION
            'Invalid sales actor accepted';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Invalid sales actor rejected';
    END;
END;
$test$;

RESET ROLE;

DO $test$
DECLARE
    v_actor UUID := gen_random_uuid();
    v_org UUID := gen_random_uuid();
    v_branch UUID := gen_random_uuid();

    v_warehouse UUID;
    v_sale UUID;
    v_payment UUID;
BEGIN
    PERFORM identity.register_principal(v_actor);

    PERFORM tenancy.onboard_organization(
        v_org,
        v_actor,
        'sales-test-' || v_org::TEXT,
        'Sales Integrity Test',
        'retail',
        'TZS',
        'Africa/Dar_es_Salaam',
        v_branch,
        'Main'
    );

    INSERT INTO commerce_inventory.warehouses (
        organization_id,
        branch_id,
        code,
        name
    )
    VALUES (
        v_org,
        v_branch,
        'SALES-TEST',
        'Test Warehouse'
    )
    RETURNING id INTO v_warehouse;


    -- Privileged rollback-only fixture.
    -- This is not a supported checkout operation.

    INSERT INTO commerce_sales.sales (
        organization_id,
        branch_id,
        warehouse_id,
        created_by,
        currency_code,
        settlement_scale,
        status,
        gross_amount,
        receipt_number,
        confirmed_at,
        completed_at,
        completed_by
    )
    VALUES (
        v_org,
        v_branch,
        v_warehouse,
        v_actor,
        'TZS',
        2,
        'completed',
        100,
        1,
        NOW(),
        NOW(),
        v_actor
    )
    RETURNING id INTO v_sale;


    INSERT INTO commerce_sales.payment_entries (
        organization_id,
        sale_id,
        entry_type,
        method,
        amount,
        actor_principal_id
    )
    VALUES (
        v_org,
        v_sale,
        'payment',
        'cash',
        100,
        v_actor
    )
    RETURNING id INTO v_payment;


    BEGIN

        UPDATE commerce_sales.sales
        SET gross_amount = 1
        WHERE id = v_sale;

        RAISE EXCEPTION 'Completed sale was mutable';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Completed sale modification denied';

    END;


    BEGIN

        UPDATE commerce_sales.payment_entries
        SET amount = 1
        WHERE id = v_payment;

        RAISE EXCEPTION 'Payment history was mutable';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Payment modification denied';

    END;


    BEGIN

        DELETE FROM commerce_sales.payment_entries
        WHERE id = v_payment;

        RAISE EXCEPTION 'Payment history was deletable';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Payment deletion denied';

    END;


    BEGIN

        PERFORM commerce_sales.validate_amount(
            100.001,
            2::SMALLINT
        );

        RAISE EXCEPTION 'Invalid precision accepted';

    EXCEPTION
        WHEN invalid_parameter_value THEN
            RAISE NOTICE
                'PASS: Invalid settlement precision rejected';

    END;

    RAISE NOTICE
        'ALL SALES DATABASE TESTS PASSED';
END;
$test$;

ROLLBACK;
