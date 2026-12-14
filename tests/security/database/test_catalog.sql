BEGIN;

DO $test$
DECLARE
    v_table RECORD;
    v_privilege TEXT;
BEGIN
    FOR v_table IN
        SELECT
            n.nspname AS schema_name,
            c.relname AS table_name,
            c.relrowsecurity,
            c.relforcerowsecurity
        FROM pg_class AS c
        JOIN pg_namespace AS n
            ON n.oid = c.relnamespace
        WHERE c.relkind = 'r'
          AND (
              n.nspname = 'commerce_catalog'
              OR (
                  n.nspname = 'governance'
                  AND c.relname = 'catalog_events'
              )
          )
    LOOP
        IF v_table.table_name <> 'units_of_measure'
           AND (
               NOT v_table.relrowsecurity
               OR NOT v_table.relforcerowsecurity
           )
        THEN
            RAISE EXCEPTION
                'Catalogue RLS missing: %',
                v_table.table_name;
        END IF;

        FOREACH v_privilege IN ARRAY ARRAY[
            'SELECT', 'INSERT', 'UPDATE',
            'DELETE', 'TRUNCATE'
        ]
        LOOP
            IF has_table_privilege(
                'perodeai_app',

                format(
                    '%I.%I',
                    v_table.schema_name,
                    v_table.table_name
                ),

                v_privilege
            ) THEN
                RAISE EXCEPTION
                    'Excessive catalogue privilege: % %',
                    v_table.table_name,
                    v_privilege;
            END IF;
        END LOOP;
    END LOOP;

    RAISE NOTICE
        'PASS: Catalogue RLS and direct privileges';


    IF (
        SELECT COUNT(*)
        FROM tenancy.role_permissions
        WHERE permission_code LIKE 'catalog.%'
    ) <> 15 THEN
        RAISE EXCEPTION 'Catalogue permission seed incorrect';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM tenancy.role_permissions
        WHERE role_code IN ('manager', 'staff', 'analyst')
          AND permission_code LIKE 'catalog.%'
          AND permission_code <> 'catalog.read'
    ) THEN
        RAISE EXCEPTION 'Catalogue role escalation';
    END IF;

    RAISE NOTICE 'PASS: Catalogue role restrictions';


    IF has_function_privilege(
        'perodeai_app',

        'commerce_catalog.require_permission(uuid,uuid,uuid,text,uuid)',

        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Internal authorization helper exposed';
    END IF;

    IF NOT has_function_privilege(
        'perodeai_app',

        'commerce_catalog.customer_write(uuid,uuid,uuid,text,uuid,jsonb,uuid)',

        'EXECUTE'
    ) THEN
        RAISE EXCEPTION 'Catalogue write interface unavailable';
    END IF;

    RAISE NOTICE 'PASS: Controlled execution privileges';


    IF NOT EXISTS (
        SELECT 1
        FROM pg_trigger
        WHERE tgrelid =
            'commerce_catalog.variant_prices'::regclass
          AND tgname = 'variant_prices_immutable'
          AND tgenabled IN ('O', 'A')
    ) THEN
        RAISE EXCEPTION 'Missing price history protection';
    END IF;

    RAISE NOTICE 'PASS: Price history immutability trigger';


    IF (
        SELECT COUNT(*)
        FROM commerce_catalog.units_of_measure
    ) <> 12 THEN
        RAISE EXCEPTION 'Incorrect measurement reference seed';
    END IF;

    RAISE NOTICE 'PASS: Measurement units';
END;
$test$;


SET LOCAL ROLE perodeai_app;

DO $test$
BEGIN
    BEGIN
        PERFORM commerce_catalog.customer_write(
            gen_random_uuid(),
            gen_random_uuid(),
            gen_random_uuid(),
            'product.create',
            NULL,
            '{"name":"Unauthorized"}'::JSONB,
            gen_random_uuid()
        );

        RAISE EXCEPTION 'Unauthorized catalogue write succeeded';

    EXCEPTION
        WHEN insufficient_privilege THEN
            RAISE NOTICE
                'PASS: Unauthorized catalogue actor rejected';
    END;
END;
$test$;

RESET ROLE;

DO $test$
DECLARE
    v_actor UUID := gen_random_uuid();
    v_org_a UUID := gen_random_uuid();
    v_org_b UUID := gen_random_uuid();
    v_product UUID := gen_random_uuid();
    v_variant UUID := gen_random_uuid();
    v_category UUID := gen_random_uuid();
    v_price UUID;
BEGIN
    PERFORM identity.register_principal(v_actor);

    PERFORM tenancy.onboard_organization(
        v_org_a,
        v_actor,
        'catalog-a-' || v_org_a::TEXT,
        'Catalogue Test A',
        'retail',
        'TZS',
        'Africa/Dar_es_Salaam',
        gen_random_uuid(),
        'Main'
    );

    PERFORM tenancy.onboard_organization(
        v_org_b,
        v_actor,
        'catalog-b-' || v_org_b::TEXT,
        'Catalogue Test B',
        'retail',
        'TZS',
        'Africa/Dar_es_Salaam',
        gen_random_uuid(),
        'Main'
    );

    INSERT INTO commerce_catalog.categories (
        id, organization_id, code, name
    )
    VALUES (
        v_category, v_org_b, 'test', 'Foreign Category'
    );

    BEGIN
        INSERT INTO commerce_catalog.products (
            organization_id, category_id, name
        )
        VALUES (
            v_org_a, v_category, 'Invalid Product'
        );

        RAISE EXCEPTION 'Cross-tenant category accepted';

    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE
                'PASS: Cross-tenant category rejected';
    END;

    INSERT INTO commerce_catalog.products (
        id, organization_id, name
    )
    VALUES (
        v_product, v_org_a, 'Catalogue Test'
    );

    BEGIN
        INSERT INTO commerce_catalog.product_variants (
            organization_id, product_id, sku
        )
        VALUES (
            v_org_b, v_product, 'INVALID'
        );

        RAISE EXCEPTION 'Cross-tenant variant accepted';

    EXCEPTION
        WHEN foreign_key_violation THEN
            RAISE NOTICE
                'PASS: Cross-tenant variant rejected';
    END;

    INSERT INTO commerce_catalog.product_variants (
        id, organization_id, product_id, sku
    )
    VALUES (
        v_variant, v_org_a, v_product, 'TEST-SKU'
    );

    INSERT INTO commerce_catalog.variant_prices (
        organization_id, variant_id, revision,
        currency_code, selling_price,
        acquisition_cost, changed_by
    )
    VALUES (
        v_org_a, v_variant, 1,
        'TZS', 25000.1250,
        12000.5000, v_actor
    )
    RETURNING id INTO v_price;

    BEGIN
        UPDATE commerce_catalog.variant_prices
        SET selling_price = 1
        WHERE id = v_price;

        RAISE EXCEPTION 'Price history was modified';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Historical price update rejected';
    END;

    BEGIN
        DELETE FROM commerce_catalog.variant_prices
        WHERE id = v_price;

        RAISE EXCEPTION 'Price history was deleted';

    EXCEPTION
        WHEN object_not_in_prerequisite_state THEN
            RAISE NOTICE
                'PASS: Historical price deletion rejected';
    END;

    BEGIN
        INSERT INTO commerce_catalog.variant_prices (
            organization_id, variant_id, revision,
            currency_code, selling_price, changed_by
        )
        VALUES (
            v_org_a, v_variant, 2,
            'TZS', 'NaN'::NUMERIC, v_actor
        );

        RAISE EXCEPTION 'Invalid numeric price accepted';

    EXCEPTION
        WHEN check_violation THEN
            RAISE NOTICE 'PASS: NaN price rejected';
    END;

    IF NOT EXISTS (
        SELECT 1
        FROM commerce_catalog.variant_prices
        WHERE id = v_price
          AND selling_price = 25000.1250
          AND acquisition_cost = 12000.5000
    ) THEN
        RAISE EXCEPTION 'Exact monetary values not preserved';
    END IF;

    RAISE NOTICE 'PASS: Exact monetary storage';

    RAISE NOTICE
        'ALL CATALOGUE SECURITY TESTS PASSED';
END;
$test$;


ROLLBACK;
