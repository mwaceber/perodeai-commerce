from django.db import migrations

SQL = r"""
ALTER TABLE tenancy.role_permissions
    DROP CONSTRAINT role_permission_format_check,
    ADD CONSTRAINT role_permission_format_check
        CHECK (
            permission_code ~
                '^[a-z][a-z0-9_]*([.][a-z][a-z0-9_]*)+$'
        );


INSERT INTO tenancy.role_permissions (
    role_code, permission_code
)
SELECT role_code, permission_code

FROM unnest(
    ARRAY[
        'owner', 'admin', 'manager',
        'staff', 'analyst'
    ]
) AS roles(role_code)

CROSS JOIN unnest(
    ARRAY['catalog.read']
) AS permissions(permission_code)

ON CONFLICT DO NOTHING;


INSERT INTO tenancy.role_permissions (
    role_code, permission_code
)
SELECT role_code, permission_code

FROM unnest(
    ARRAY['owner', 'admin']
) AS roles(role_code)

CROSS JOIN unnest(
    ARRAY[
        'catalog.write',
        'catalog.price.write',
        'catalog.cost.read',
        'catalog.supplier.manage',
        'catalog.audit.read'
    ]
) AS permissions(permission_code)

ON CONFLICT DO NOTHING;


GRANT USAGE ON SCHEMA commerce_catalog
TO perodeai_app;


DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'categories',
        'products',
        'product_variants',
        'variant_identifiers',
        'attribute_definitions',
        'product_attribute_values',
        'variant_attribute_values',
        'variant_prices',
        'suppliers',
        'variant_suppliers',
        'product_media'
    ]
    LOOP
        EXECUTE format(
            'ALTER TABLE commerce_catalog.%I
             ENABLE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'ALTER TABLE commerce_catalog.%I
             FORCE ROW LEVEL SECURITY',
            v_table
        );

        EXECUTE format(
            'CREATE POLICY catalog_owner_access
             ON commerce_catalog.%I
             FOR ALL TO perodeai_owner
             USING (TRUE)
             WITH CHECK (TRUE)',
            v_table
        );
    END LOOP;
END;
$block$;


ALTER TABLE governance.catalog_events
    ENABLE ROW LEVEL SECURITY;

ALTER TABLE governance.catalog_events
    FORCE ROW LEVEL SECURITY;

CREATE POLICY catalog_events_owner
ON governance.catalog_events
FOR ALL TO perodeai_owner
USING (TRUE)
WITH CHECK (TRUE);
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.require_permission(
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
        RAISE EXCEPTION 'Catalogue access denied'
            USING ERRCODE = '42501';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.valid_transition(
    p_old TEXT,
    p_new TEXT
)
RETURNS BOOLEAN
LANGUAGE SQL
IMMUTABLE
SET search_path = pg_catalog, pg_temp
AS $function$
    SELECT COALESCE(
        p_old = p_new

        OR (
            p_old = 'draft'
            AND p_new IN ('active', 'archived')
        )

        OR (
            p_old = 'active'
            AND p_new = 'inactive'
        )

        OR (
            p_old = 'inactive'
            AND p_new IN ('active', 'archived')
        ),
        FALSE
    );
$function$;


CREATE FUNCTION commerce_catalog.assert_product_ready(
    p_org UUID,
    p_product UUID
)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM commerce_catalog.products
        WHERE organization_id = p_org
          AND id = p_product
          AND status = 'active'
    )
    AND NOT EXISTS (
        SELECT 1
        FROM commerce_catalog.product_variants AS v
        WHERE v.organization_id = p_org
          AND v.product_id = p_product
          AND v.status = 'active'
          AND EXISTS (
              SELECT 1
              FROM commerce_catalog.variant_prices AS p
              WHERE p.organization_id = v.organization_id
                AND p.variant_id = v.id
          )
    ) THEN
        RAISE EXCEPTION 'Active product requires an active priced variant'
            USING ERRCODE = '22023';
    END IF;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.customer_write(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_action TEXT,
    p_id UUID,
    p_data JSONB,
    p_request UUID
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_id UUID;
    v_parent UUID;
    v_variant UUID;
    v_old_status TEXT;
    v_new_status TEXT;
    v_version BIGINT;
    v_revision BIGINT;
    v_currency TEXT;
    v_permission TEXT;
    v_result JSONB;
BEGIN
    IF p_data IS NULL
       OR jsonb_typeof(p_data) <> 'object'
       OR octet_length(p_data::TEXT) > 65536
    THEN
        RAISE EXCEPTION 'Invalid catalogue payload'
            USING ERRCODE = '22023';
    END IF;

    v_permission := CASE
        WHEN p_action = 'price.create'
            THEN 'catalog.price.write'
        WHEN p_action IN (
            'supplier.create', 'supplier.update',
            'supplier.link'
        )
            THEN 'catalog.supplier.manage'
        ELSE 'catalog.write'
    END;

    PERFORM commerce_catalog.require_permission(
        p_actor, p_session_version,
        p_org, v_permission, p_request
    );


    CASE p_action

    WHEN 'category.create' THEN

        INSERT INTO commerce_catalog.categories (
            organization_id,
            parent_id,
            code,
            name,
            description
        )
        VALUES (
            p_org,
            (p_data ->> 'parent_id')::UUID,
            p_data ->> 'code',
            btrim(p_data ->> 'name'),
            COALESCE(p_data ->> 'description', '')
        )
        RETURNING id INTO v_id;


    WHEN 'category.update' THEN

        UPDATE commerce_catalog.categories
        SET name = btrim(p_data ->> 'name'),
            description = COALESCE(
                p_data ->> 'description', ''
            ),
            is_active = (p_data ->> 'is_active')::BOOLEAN

        WHERE organization_id = p_org
          AND id = p_id

        RETURNING id INTO v_id;


    WHEN 'product.create' THEN

        INSERT INTO commerce_catalog.products (
            organization_id,
            category_id,
            name,
            brand,
            description,
            product_type
        )
        VALUES (
            p_org,
            (p_data ->> 'category_id')::UUID,
            btrim(p_data ->> 'name'),
            COALESCE(p_data ->> 'brand', ''),
            COALESCE(p_data ->> 'description', ''),
            COALESCE(
                p_data ->> 'product_type', 'physical'
            )
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'id', v_id,
            'version', 1
        );


    WHEN 'product.update' THEN

        UPDATE commerce_catalog.products
        SET
            category_id =
                (p_data ->> 'category_id')::UUID,

            name = btrim(p_data ->> 'name'),

            brand = COALESCE(
                p_data ->> 'brand', ''
            ),

            description = COALESCE(
                p_data ->> 'description', ''
            ),

            version = version + 1

        WHERE organization_id = p_org
          AND id = p_id
          AND status <> 'archived'
          AND version =
              (p_data ->> 'expected_version')::BIGINT

        RETURNING id, version
        INTO v_id, v_version;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Product state conflict'
                USING ERRCODE = '23505';
        END IF;

        v_result := jsonb_build_object(
            'id', v_id,
            'version', v_version
        );


    WHEN 'variant.create' THEN

        v_parent := (p_data ->> 'product_id')::UUID;

        PERFORM 1
        FROM commerce_catalog.products
        WHERE organization_id = p_org
          AND id = v_parent
          AND status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Product unavailable'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_catalog.product_variants (
            organization_id,
            product_id,
            sku,
            name,
            unit_code
        )
        VALUES (
            p_org,
            v_parent,
            p_data ->> 'sku',
            COALESCE(p_data ->> 'name', 'Default'),
            COALESCE(p_data ->> 'unit_code', 'EA')
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'id', v_id,
            'version', 1
        );


    WHEN 'variant.update' THEN

        UPDATE commerce_catalog.product_variants AS v
        SET name = btrim(p_data ->> 'name'),
            version = v.version + 1

        WHERE v.organization_id = p_org
          AND v.id = p_id
          AND v.status <> 'archived'
          AND v.version =
              (p_data ->> 'expected_version')::BIGINT

          AND EXISTS (
              SELECT 1
              FROM commerce_catalog.products AS p
              WHERE p.organization_id = v.organization_id
                AND p.id = v.product_id
                AND p.status <> 'archived'
          )

        RETURNING v.id, v.version
        INTO v_id, v_version;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant state conflict'
                USING ERRCODE = '23505';
        END IF;

        v_result := jsonb_build_object(
            'id', v_id,
            'version', v_version
        );


    WHEN 'product.status' THEN

        SELECT status, version
        INTO v_old_status, v_version

        FROM commerce_catalog.products

        WHERE organization_id = p_org
          AND id = p_id

        FOR UPDATE;

        IF NOT FOUND OR v_version IS DISTINCT FROM
            (p_data ->> 'expected_version')::BIGINT
        THEN
            RAISE EXCEPTION 'Product state conflict'
                USING ERRCODE = '23505';
        END IF;

        v_new_status := p_data ->> 'status';

        IF NOT commerce_catalog.valid_transition(
            v_old_status, v_new_status
        ) THEN
            RAISE EXCEPTION 'Invalid product transition'
                USING ERRCODE = '22023';
        END IF;

        UPDATE commerce_catalog.products

        SET status = v_new_status,
            version = version + 1

        WHERE organization_id = p_org
          AND id = p_id

        RETURNING id, version
        INTO v_id, v_version;

        PERFORM commerce_catalog.assert_product_ready(
            p_org, p_id
        );

        v_result := jsonb_build_object(
            'id', v_id,
            'version', v_version
        );


    WHEN 'variant.status' THEN

        SELECT status, version, product_id
        INTO v_old_status, v_version, v_parent

        FROM commerce_catalog.product_variants

        WHERE organization_id = p_org
          AND id = p_id

        FOR UPDATE;

        IF NOT FOUND OR v_version IS DISTINCT FROM
            (p_data ->> 'expected_version')::BIGINT
        THEN
            RAISE EXCEPTION 'Variant state conflict'
                USING ERRCODE = '23505';
        END IF;

        v_new_status := p_data ->> 'status';

        IF NOT commerce_catalog.valid_transition(
            v_old_status, v_new_status
        ) THEN
            RAISE EXCEPTION 'Invalid variant transition'
                USING ERRCODE = '22023';
        END IF;

        IF v_new_status = 'active' THEN
            IF NOT EXISTS (
                SELECT 1
                FROM commerce_catalog.variant_prices
                WHERE organization_id = p_org
                  AND variant_id = p_id
            ) OR NOT EXISTS (
                SELECT 1
                FROM commerce_catalog.products
                WHERE organization_id = p_org
                  AND id = v_parent
                  AND status <> 'archived'
            ) THEN
                RAISE EXCEPTION 'Variant is not sellable'
                    USING ERRCODE = '22023';
            END IF;
        END IF;

        UPDATE commerce_catalog.product_variants

        SET status = v_new_status,
            version = version + 1

        WHERE organization_id = p_org
          AND id = p_id

        RETURNING id, version
        INTO v_id, v_version;

        PERFORM commerce_catalog.assert_product_ready(
            p_org, v_parent
        );

        v_result := jsonb_build_object(
            'id', v_id,
            'version', v_version
        );
"""

SQL += r"""

    WHEN 'identifier.create' THEN

        INSERT INTO commerce_catalog.variant_identifiers (
            organization_id,
            variant_id,
            identifier_type,
            identifier_value
        )
        VALUES (
            p_org,
            (p_data ->> 'variant_id')::UUID,
            p_data ->> 'identifier_type',
            btrim(p_data ->> 'identifier_value')
        )
        RETURNING id INTO v_id;


    WHEN 'attribute.create' THEN

        INSERT INTO commerce_catalog.attribute_definitions (
            organization_id,
            code,
            name,
            applies_to,
            value_type,
            unit_code,
            allowed_values
        )
        VALUES (
            p_org,
            p_data ->> 'code',
            btrim(p_data ->> 'name'),
            p_data ->> 'applies_to',
            p_data ->> 'value_type',
            p_data ->> 'unit_code',

            ARRAY(
                SELECT jsonb_array_elements_text(
                    COALESCE(
                        p_data -> 'allowed_values',
                        '[]'::JSONB
                    )
                )
            )
        )
        RETURNING id INTO v_id;


    WHEN 'product.attribute.set' THEN

        PERFORM 1
        FROM commerce_catalog.products
        WHERE organization_id = p_org
          AND id = p_id
          AND status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Product unavailable'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_catalog.product_attribute_values (
            organization_id,
            product_id,
            attribute_id,
            value
        )
        VALUES (
            p_org,
            p_id,
            (p_data ->> 'attribute_id')::UUID,
            p_data -> 'value'
        )
        ON CONFLICT (
            organization_id,
            product_id,
            attribute_id
        )
        DO UPDATE SET value = EXCLUDED.value;

        v_id := p_id;


    WHEN 'variant.attribute.set' THEN

        PERFORM 1
        FROM commerce_catalog.product_variants AS v
        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id
        WHERE v.organization_id = p_org
          AND v.id = p_id
          AND v.status <> 'archived'
          AND p.status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant unavailable'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_catalog.variant_attribute_values (
            organization_id,
            variant_id,
            attribute_id,
            value
        )
        VALUES (
            p_org,
            p_id,
            (p_data ->> 'attribute_id')::UUID,
            p_data -> 'value'
        )
        ON CONFLICT (
            organization_id,
            variant_id,
            attribute_id
        )
        DO UPDATE SET value = EXCLUDED.value;

        v_id := p_id;
"""

SQL += r"""

    WHEN 'price.create' THEN

        SELECT v.id
        INTO v_variant

        FROM commerce_catalog.product_variants AS v

        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id

        WHERE v.organization_id = p_org
          AND v.id = p_id
          AND v.status <> 'archived'
          AND p.status <> 'archived'

        FOR UPDATE OF v;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant unavailable'
                USING ERRCODE = '22023';
        END IF;

        SELECT COALESCE(MAX(revision), 0)
        INTO v_revision

        FROM commerce_catalog.variant_prices

        WHERE organization_id = p_org
          AND variant_id = p_id;

        IF v_revision IS DISTINCT FROM
            (p_data ->> 'expected_revision')::BIGINT
        THEN
            RAISE EXCEPTION 'Price revision conflict'
                USING ERRCODE = '23505';
        END IF;

        SELECT base_currency
        INTO STRICT v_currency
        FROM tenancy.organizations
        WHERE id = p_org;

        -- Reject excess fractional precision instead
        -- of allowing NUMERIC typmod to round silently.

        IF scale(
            (p_data ->> 'selling_price')::NUMERIC
        ) > 4 OR (
            p_data ->> 'acquisition_cost' IS NOT NULL
            AND scale(
                (p_data ->> 'acquisition_cost')::NUMERIC
            ) > 4
        ) THEN
            RAISE EXCEPTION 'Invalid price precision'
                USING ERRCODE = '22023';
        END IF;

        INSERT INTO commerce_catalog.variant_prices (
            organization_id,
            variant_id,
            revision,
            currency_code,
            selling_price,
            acquisition_cost,
            reason,
            changed_by
        )
        VALUES (
            p_org,
            p_id,
            v_revision + 1,
            v_currency,
            (p_data ->> 'selling_price')::NUMERIC,
            (p_data ->> 'acquisition_cost')::NUMERIC,
            COALESCE(p_data ->> 'reason', ''),
            p_actor
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'id', v_id,
            'revision', v_revision + 1
        );
"""

SQL += r"""

    WHEN 'supplier.create' THEN

        INSERT INTO commerce_catalog.suppliers (
            organization_id,
            code,
            name,
            email,
            phone
        )
        VALUES (
            p_org,
            p_data ->> 'code',
            btrim(p_data ->> 'name'),
            COALESCE(p_data ->> 'email', ''),
            COALESCE(p_data ->> 'phone', '')
        )
        RETURNING id INTO v_id;


    WHEN 'supplier.update' THEN

        UPDATE commerce_catalog.suppliers

        SET name = btrim(p_data ->> 'name'),
            email = COALESCE(p_data ->> 'email', ''),
            phone = COALESCE(p_data ->> 'phone', ''),
            is_active = (p_data ->> 'is_active')::BOOLEAN

        WHERE organization_id = p_org
          AND id = p_id

        RETURNING id INTO v_id;


    WHEN 'supplier.link' THEN

        v_variant := (p_data ->> 'variant_id')::UUID;

        PERFORM 1
        FROM commerce_catalog.product_variants AS v
        JOIN commerce_catalog.products AS p
          ON p.organization_id = v.organization_id
         AND p.id = v.product_id
        WHERE v.organization_id = p_org
          AND v.id = v_variant
          AND v.status <> 'archived'
          AND p.status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant unavailable'
                USING ERRCODE = '22023';
        END IF;

        PERFORM 1
        FROM commerce_catalog.suppliers
        WHERE organization_id = p_org
          AND id = (p_data ->> 'supplier_id')::UUID
          AND is_active;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Supplier unavailable'
                USING ERRCODE = '22023';
        END IF;

        IF COALESCE(
            (p_data ->> 'is_preferred')::BOOLEAN,
            FALSE
        ) THEN
            UPDATE commerce_catalog.variant_suppliers
            SET is_preferred = FALSE
            WHERE organization_id = p_org
              AND variant_id = v_variant
              AND is_preferred;
        END IF;

        INSERT INTO commerce_catalog.variant_suppliers (
            organization_id,
            variant_id,
            supplier_id,
            supplier_sku,
            lead_time_days,
            is_preferred
        )
        VALUES (
            p_org,
            v_variant,
            (p_data ->> 'supplier_id')::UUID,
            COALESCE(p_data ->> 'supplier_sku', ''),
            (p_data ->> 'lead_time_days')::INTEGER,
            COALESCE(
                (p_data ->> 'is_preferred')::BOOLEAN,
                FALSE
            )
        )
        ON CONFLICT (
            organization_id, variant_id, supplier_id
        )
        DO UPDATE SET
            supplier_sku = EXCLUDED.supplier_sku,
            lead_time_days = EXCLUDED.lead_time_days,
            is_preferred = EXCLUDED.is_preferred;

        v_id := v_variant;


    WHEN 'media.create' THEN

        INSERT INTO commerce_catalog.product_media (
            organization_id,
            product_id,
            content_type,
            byte_size,
            checksum_sha256,
            alt_text,
            sort_order
        )
        VALUES (
            p_org,
            (p_data ->> 'product_id')::UUID,
            p_data ->> 'content_type',
            (p_data ->> 'byte_size')::BIGINT,
            p_data ->> 'checksum_sha256',
            COALESCE(p_data ->> 'alt_text', ''),
            COALESCE(
                (p_data ->> 'sort_order')::INTEGER,
                0
            )
        )
        RETURNING id INTO v_id;

        v_result := jsonb_build_object(
            'id', v_id,
            'status', 'pending'
        );


    ELSE
        RAISE EXCEPTION 'Unsupported catalogue operation'
            USING ERRCODE = '22023';

    END CASE;


    IF v_id IS NULL THEN
        RAISE EXCEPTION 'Catalogue resource unavailable'
            USING ERRCODE = '42501';
    END IF;

    RETURN COALESCE(
        v_result,
        jsonb_build_object('id', v_id)
    );
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.customer_search(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_search TEXT,
    p_category UUID,
    p_status TEXT,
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
    v_result JSONB;
    v_search TEXT;
BEGIN
    PERFORM commerce_catalog.require_permission(
        p_actor, p_session_version,
        p_org, 'catalog.read', p_request
    );

    IF p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 100
       OR p_offset IS NULL
       OR p_offset NOT BETWEEN 0 AND 100000
       OR char_length(COALESCE(p_search, '')) > 200
    THEN
        RAISE EXCEPTION 'Invalid search parameters'
            USING ERRCODE = '22023';
    END IF;

    IF p_status IS NOT NULL AND p_status NOT IN (
        'draft', 'active', 'inactive', 'archived'
    ) THEN
        RAISE EXCEPTION 'Invalid product status'
            USING ERRCODE = '22023';
    END IF;

    v_search := lower(btrim(COALESCE(p_search, '')));

    SELECT COALESCE(
        jsonb_agg(
            to_jsonb(x)
            ORDER BY x.name, x.id
        ),
        '[]'::JSONB
    )
    INTO v_result

    FROM (
        SELECT
            p.id,
            p.category_id,
            p.name,
            p.brand,
            p.description,
            p.product_type,
            p.status,
            p.version,
            p.created_at,
            p.updated_at

        FROM commerce_catalog.products AS p

        WHERE p.organization_id = p_org

          AND (
              p_category IS NULL
              OR p.category_id = p_category
          )

          AND (
              p_status IS NULL
              OR p.status = p_status
          )

          AND (
              v_search = ''

              OR strpos(lower(p.name), v_search) > 0

              OR strpos(lower(p.brand), v_search) > 0

              OR EXISTS (
                  SELECT 1
                  FROM commerce_catalog.product_variants AS v
                  WHERE v.organization_id = p.organization_id
                    AND v.product_id = p.id
                    AND strpos(lower(v.sku), v_search) > 0
              )

              OR EXISTS (
                  SELECT 1

                  FROM commerce_catalog.variant_identifiers AS i

                  JOIN commerce_catalog.product_variants AS v
                    ON v.organization_id = i.organization_id
                   AND v.id = i.variant_id

                  WHERE v.organization_id = p.organization_id
                    AND v.product_id = p.id
                    AND lower(i.identifier_value) = v_search
              )
          )

        ORDER BY p.name, p.id

        LIMIT p_limit OFFSET p_offset
    ) AS x;

    RETURN v_result;
END;
$function$;
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.customer_read(
    p_actor UUID,
    p_session_version UUID,
    p_org UUID,
    p_resource TEXT,
    p_id UUID,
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
    v_table TEXT;
    v_filter TEXT;
    v_sort TEXT;
BEGIN
    v_permission := CASE
        WHEN p_resource IN ('suppliers', 'variant-suppliers')
            THEN 'catalog.supplier.manage'
        WHEN p_resource = 'price-history-cost'
            THEN 'catalog.cost.read'
        WHEN p_resource = 'events'
            THEN 'catalog.audit.read'
        ELSE 'catalog.read'
    END;

    PERFORM commerce_catalog.require_permission(
        p_actor, p_session_version,
        p_org, v_permission, p_request
    );

    IF p_limit IS NULL
       OR p_limit NOT BETWEEN 1 AND 100
       OR p_offset IS NULL
       OR p_offset NOT BETWEEN 0 AND 100000
    THEN
        RAISE EXCEPTION 'Invalid pagination'
            USING ERRCODE = '22023';
    END IF;


    IF p_resource = 'units' THEN

        SELECT jsonb_agg(to_jsonb(u) ORDER BY u.code)
        INTO v_result
        FROM commerce_catalog.units_of_measure AS u;

        RETURN COALESCE(v_result, '[]'::JSONB);


    ELSIF p_resource IN (
        'price-history',
        'price-history-cost'
    ) THEN

        SELECT jsonb_agg(
            jsonb_build_object(
                'id', x.id,
                'variant_id', x.variant_id,
                'revision', x.revision,
                'currency_code', x.currency_code,
                'selling_price', x.selling_price::TEXT,
                'effective_at', x.effective_at
            )
            ||
            CASE
                WHEN p_resource = 'price-history-cost'
                THEN jsonb_build_object(
                    'acquisition_cost',
                    x.acquisition_cost::TEXT,
                    'reason', x.reason,
                    'changed_by', x.changed_by
                )
                ELSE '{}'::JSONB
            END
            ORDER BY x.revision DESC
        )
        INTO v_result

        FROM (
            SELECT *
            FROM commerce_catalog.variant_prices
            WHERE organization_id = p_org
              AND variant_id = p_id
            ORDER BY revision DESC
            LIMIT p_limit OFFSET p_offset
        ) AS x;

        RETURN COALESCE(v_result, '[]'::JSONB);


    ELSIF p_resource = 'variants' THEN

        SELECT jsonb_agg(
            to_jsonb(x)
            ORDER BY x.sku, x.id
        )
        INTO v_result

        FROM (
            SELECT
                v.id,
                v.product_id,
                v.sku,
                v.name,
                v.unit_code,
                v.status,
                v.version,
                v.created_at,
                v.updated_at,

                (
                    p.status = 'active'
                    AND v.status = 'active'
                    AND price.revision IS NOT NULL
                ) AS is_sellable,

                price.selling_price::TEXT AS selling_price,

                price.currency_code,

                price.revision AS price_revision

            FROM commerce_catalog.product_variants AS v

            JOIN commerce_catalog.products AS p
              ON p.organization_id = v.organization_id
             AND p.id = v.product_id

            LEFT JOIN LATERAL (
                SELECT
                    selling_price,
                    currency_code,
                    revision
                FROM commerce_catalog.variant_prices AS vp
                WHERE vp.organization_id = v.organization_id
                  AND vp.variant_id = v.id
                ORDER BY vp.revision DESC
                LIMIT 1
            ) AS price ON TRUE

            WHERE v.organization_id = p_org
              AND (
                  p_id IS NULL
                  OR v.product_id = p_id
              )

            ORDER BY v.sku, v.id
            LIMIT p_limit OFFSET p_offset
        ) AS x;

        RETURN COALESCE(v_result, '[]'::JSONB);

    END IF;


    -- Remaining resource identifiers are mapped to
    -- internal constants, not caller-supplied SQL.

    v_filter := 'TRUE';
    v_sort := 'id';

    CASE p_resource

        WHEN 'categories' THEN
            v_table := 'commerce_catalog.categories';

        WHEN 'attributes' THEN
            v_table := 'commerce_catalog.attribute_definitions';

        WHEN 'identifiers' THEN
            v_table := 'commerce_catalog.variant_identifiers';
            v_filter := 'variant_id = $2';

        WHEN 'product-attributes' THEN
            v_table :=
                'commerce_catalog.product_attribute_values';
            v_filter := 'product_id = $2';
            v_sort := 'attribute_id';

        WHEN 'variant-attributes' THEN
            v_table :=
                'commerce_catalog.variant_attribute_values';
            v_filter := 'variant_id = $2';
            v_sort := 'attribute_id';

        WHEN 'suppliers' THEN
            v_table := 'commerce_catalog.suppliers';

        WHEN 'variant-suppliers' THEN
            v_table := 'commerce_catalog.variant_suppliers';
            v_filter := 'variant_id = $2';
            v_sort := 'supplier_id';

        WHEN 'media' THEN
            v_table := 'commerce_catalog.product_media';
            v_filter := 'product_id = $2';
            v_sort := 'sort_order, id';

        WHEN 'events' THEN
            v_table := 'governance.catalog_events';
            v_sort := 'occurred_at DESC, id';

        ELSE
            RAISE EXCEPTION 'Unsupported catalogue resource'
                USING ERRCODE = '22023';

    END CASE;

    EXECUTE format(
        'SELECT COALESCE(
             jsonb_agg(to_jsonb(x) ORDER BY %s),
             ''[]''::JSONB
         )
         FROM (
             SELECT *
             FROM %s
             WHERE organization_id = $1
               AND (%s)
             ORDER BY %s
             LIMIT $3 OFFSET $4
         ) AS x',

        v_sort, v_table, v_filter, v_sort
    )

    INTO v_result

    USING p_org, p_id, p_limit, p_offset;

    RETURN v_result;
END;
$function$;
"""

SQL += r"""
REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_catalog
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;


GRANT EXECUTE ON FUNCTION
    commerce_catalog.customer_write(
        UUID, UUID, UUID, TEXT, UUID, JSONB, UUID
    ),

    commerce_catalog.customer_search(
        UUID, UUID, UUID, TEXT,
        UUID, TEXT, INTEGER, INTEGER, UUID
    ),

    commerce_catalog.customer_read(
        UUID, UUID, UUID, TEXT,
        UUID, INTEGER, INTEGER, UUID
    )

TO perodeai_app;


REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_catalog
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON governance.catalog_events
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.require_mutable_parent()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_row JSONB := to_jsonb(NEW);
    v_org UUID;
    v_product UUID;
    v_variant UUID;
BEGIN
    v_org := (v_row ->> 'organization_id')::UUID;
    v_product := (v_row ->> 'product_id')::UUID;
    v_variant := (v_row ->> 'variant_id')::UUID;

    IF v_variant IS NOT NULL THEN

        SELECT product_id
        INTO v_product

        FROM commerce_catalog.product_variants

        WHERE organization_id = v_org
          AND id = v_variant
          AND status <> 'archived';

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Variant unavailable'
                USING ERRCODE = '22023';
        END IF;

    END IF;

    IF v_product IS NOT NULL
       AND NOT EXISTS (
           SELECT 1
           FROM commerce_catalog.products
           WHERE organization_id = v_org
             AND id = v_product
             AND status <> 'archived'
       )
    THEN
        RAISE EXCEPTION 'Product unavailable'
            USING ERRCODE = '22023';
    END IF;

    RETURN NEW;
END;
$function$;


DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'variant_identifiers',
        'product_attribute_values',
        'variant_attribute_values',
        'variant_suppliers',
        'product_media'
    ]
    LOOP
        EXECUTE format(
            'CREATE TRIGGER require_mutable_parent
             BEFORE INSERT OR UPDATE
             ON commerce_catalog.%I
             FOR EACH ROW
             EXECUTE FUNCTION
                 commerce_catalog.require_mutable_parent()',
            v_table
        );
    END LOOP;
END;
$block$;


REVOKE ALL ON FUNCTION
    commerce_catalog.require_mutable_parent()
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_catalog_foundation"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
