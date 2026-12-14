from django.db import migrations

SQL = r"""
CREATE TABLE commerce_catalog.units_of_measure (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    dimension TEXT NOT NULL CHECK (
        dimension IN (
            'count', 'mass', 'volume',
            'length', 'time'
        )
    ),

    factor_to_base NUMERIC(20, 9) NOT NULL
        CHECK (
            factor_to_base > 0
            AND factor_to_base <> 'NaN'::NUMERIC
        )
);

INSERT INTO commerce_catalog.units_of_measure (
    code, name, dimension, factor_to_base
)
VALUES
    ('EA', 'Each', 'count', 1),
    ('DOZ', 'Dozen', 'count', 12),

    ('G', 'Gram', 'mass', 1),
    ('KG', 'Kilogram', 'mass', 1000),
    ('MG', 'Milligram', 'mass', 0.001),

    ('ML', 'Millilitre', 'volume', 1),
    ('L', 'Litre', 'volume', 1000),

    ('MM', 'Millimetre', 'length', 1),
    ('CM', 'Centimetre', 'length', 10),
    ('M', 'Metre', 'length', 1000),

    ('MIN', 'Minute', 'time', 1),
    ('H', 'Hour', 'time', 60);
"""

SQL += r"""
CREATE TABLE commerce_catalog.categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    parent_id UUID,

    code TEXT NOT NULL CHECK (
        code ~ '^[a-z0-9][a-z0-9_-]{0,79}$'
    ),

    name TEXT NOT NULL CHECK (
        char_length(btrim(name)) BETWEEN 1 AND 200
    ),

    description TEXT NOT NULL DEFAULT '',

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, code),

    CHECK (parent_id IS DISTINCT FROM id),

    FOREIGN KEY (organization_id, parent_id)
        REFERENCES commerce_catalog.categories (
            organization_id, id
        )
);

CREATE INDEX categories_parent_idx
ON commerce_catalog.categories (
    organization_id, parent_id
);
"""

SQL += r"""
CREATE TABLE commerce_catalog.products (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    category_id UUID,

    name TEXT NOT NULL CHECK (
        char_length(btrim(name)) BETWEEN 1 AND 200
    ),

    brand TEXT NOT NULL DEFAULT ''
        CHECK (char_length(brand) <= 150),

    description TEXT NOT NULL DEFAULT ''
        CHECK (char_length(description) <= 10000),

    product_type TEXT NOT NULL DEFAULT 'physical'
        CHECK (
            product_type IN ('physical', 'service')
        ),

    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (
            status IN (
                'draft', 'active',
                'inactive', 'archived'
            )
        ),

    version BIGINT NOT NULL DEFAULT 1
        CHECK (version > 0),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    FOREIGN KEY (organization_id, category_id)
        REFERENCES commerce_catalog.categories (
            organization_id, id
        )
);

CREATE INDEX products_org_status_idx
ON commerce_catalog.products (
    organization_id, status, id
);

CREATE INDEX products_org_category_idx
ON commerce_catalog.products (
    organization_id, category_id
);


CREATE TABLE commerce_catalog.product_variants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    product_id UUID NOT NULL,

    sku TEXT NOT NULL CHECK (
        sku ~ '^[A-Z0-9][A-Z0-9._-]{0,79}$'
    ),

    name TEXT NOT NULL DEFAULT 'Default'
        CHECK (
            char_length(btrim(name)) BETWEEN 1 AND 200
        ),

    unit_code TEXT NOT NULL DEFAULT 'EA'
        REFERENCES commerce_catalog.units_of_measure(code),

    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (
            status IN (
                'draft', 'active',
                'inactive', 'archived'
            )
        ),

    version BIGINT NOT NULL DEFAULT 1
        CHECK (version > 0),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, sku),

    FOREIGN KEY (organization_id, product_id)
        REFERENCES commerce_catalog.products (
            organization_id, id
        )
);

CREATE INDEX variants_product_idx
ON commerce_catalog.product_variants (
    organization_id, product_id, status
);
"""

SQL += r"""
CREATE TABLE commerce_catalog.variant_identifiers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    identifier_type TEXT NOT NULL CHECK (
        identifier_type IN (
            'barcode', 'external', 'internal'
        )
    ),

    identifier_value TEXT NOT NULL CHECK (
        char_length(btrim(identifier_value))
            BETWEEN 1 AND 128
    ),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (
        organization_id,
        identifier_type,
        identifier_value
    ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        )
);

CREATE INDEX variant_identifiers_variant_idx
ON commerce_catalog.variant_identifiers (
    organization_id, variant_id
);
"""

SQL += r"""
CREATE TABLE commerce_catalog.attribute_definitions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    code TEXT NOT NULL CHECK (
        code ~ '^[a-z][a-z0-9_]{0,63}$'
    ),

    name TEXT NOT NULL CHECK (
        char_length(btrim(name)) BETWEEN 1 AND 150
    ),

    applies_to TEXT NOT NULL CHECK (
        applies_to IN ('product', 'variant')
    ),

    value_type TEXT NOT NULL CHECK (
        value_type IN (
            'text', 'number', 'boolean', 'choice'
        )
    ),

    unit_code TEXT
        REFERENCES commerce_catalog.units_of_measure(code),

    allowed_values TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, applies_to, code),

    CHECK (
        unit_code IS NULL
        OR value_type = 'number'
    ),

    CHECK (
        (
            value_type = 'choice'
            AND cardinality(allowed_values) BETWEEN 1 AND 100
        )
        OR
        (
            value_type <> 'choice'
            AND cardinality(allowed_values) = 0
        )
    ),

    CHECK (
        array_position(allowed_values, NULL) IS NULL
    )
);


CREATE TABLE commerce_catalog.product_attribute_values (
    organization_id UUID NOT NULL,

    product_id UUID NOT NULL,

    attribute_id UUID NOT NULL,

    value JSONB NOT NULL,

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (
        organization_id, product_id, attribute_id
    ),

    FOREIGN KEY (organization_id, product_id)
        REFERENCES commerce_catalog.products (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, attribute_id)
        REFERENCES commerce_catalog.attribute_definitions (
            organization_id, id
        ),

    CHECK (
        jsonb_typeof(value) IN (
            'string', 'number', 'boolean'
        )
    )
);


CREATE TABLE commerce_catalog.variant_attribute_values (
    organization_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    attribute_id UUID NOT NULL,

    value JSONB NOT NULL,

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (
        organization_id, variant_id, attribute_id
    ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, attribute_id)
        REFERENCES commerce_catalog.attribute_definitions (
            organization_id, id
        ),

    CHECK (
        jsonb_typeof(value) IN (
            'string', 'number', 'boolean'
        )
    )
);

CREATE INDEX product_attributes_definition_idx
ON commerce_catalog.product_attribute_values (
    organization_id, attribute_id
);

CREATE INDEX variant_attributes_definition_idx
ON commerce_catalog.variant_attribute_values (
    organization_id, attribute_id
);
"""

SQL += r"""
CREATE FUNCTION commerce_catalog.validate_attribute_value()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_definition commerce_catalog.attribute_definitions%ROWTYPE;
    v_scope TEXT;
    v_type TEXT;
BEGIN
    SELECT *
    INTO STRICT v_definition
    FROM commerce_catalog.attribute_definitions
    WHERE organization_id = NEW.organization_id
      AND id = NEW.attribute_id;

    v_scope := CASE
        WHEN TG_TABLE_NAME = 'product_attribute_values'
        THEN 'product'
        ELSE 'variant'
    END;

    IF v_definition.applies_to <> v_scope THEN
        RAISE EXCEPTION 'Incorrect attribute scope'
            USING ERRCODE = '22023';
    END IF;

    v_type := jsonb_typeof(NEW.value);

    IF (
        v_definition.value_type IN ('text', 'choice')
        AND v_type <> 'string'
    ) OR (
        v_definition.value_type = 'number'
        AND v_type <> 'number'
    ) OR (
        v_definition.value_type = 'boolean'
        AND v_type <> 'boolean'
    ) THEN
        RAISE EXCEPTION 'Incorrect attribute value type'
            USING ERRCODE = '22023';
    END IF;

    IF v_type = 'string'
       AND char_length(NEW.value #>> '{}') > 1000
    THEN
        RAISE EXCEPTION 'Attribute value too long'
            USING ERRCODE = '22023';
    END IF;

    IF v_definition.value_type = 'choice'
       AND NOT (
           (NEW.value #>> '{}')
           = ANY(v_definition.allowed_values)
       )
    THEN
        RAISE EXCEPTION 'Unsupported attribute choice'
            USING ERRCODE = '22023';
    END IF;

    NEW.updated_at := clock_timestamp();

    RETURN NEW;
END;
$function$;


CREATE TRIGGER validate_product_attribute
BEFORE INSERT OR UPDATE
ON commerce_catalog.product_attribute_values
FOR EACH ROW
EXECUTE FUNCTION commerce_catalog.validate_attribute_value();


CREATE TRIGGER validate_variant_attribute
BEFORE INSERT OR UPDATE
ON commerce_catalog.variant_attribute_values
FOR EACH ROW
EXECUTE FUNCTION commerce_catalog.validate_attribute_value();
"""

SQL += r"""
CREATE TABLE commerce_catalog.variant_prices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    revision BIGINT NOT NULL
        CHECK (revision > 0),

    currency_code TEXT NOT NULL
        CHECK (currency_code ~ '^[A-Z]{3}$'),

    selling_price NUMERIC(18, 4) NOT NULL
        CHECK (
            selling_price >= 0
            AND selling_price <> 'NaN'::NUMERIC
        ),

    acquisition_cost NUMERIC(18, 4)
        CHECK (
            acquisition_cost >= 0
            AND acquisition_cost <> 'NaN'::NUMERIC
        ),

    reason TEXT NOT NULL DEFAULT ''
        CHECK (char_length(reason) <= 500),

    changed_by UUID NOT NULL
        REFERENCES identity.principals(id),

    effective_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp(),

    UNIQUE (
        organization_id, variant_id, revision
    ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        )
);


CREATE INDEX variant_prices_effective_idx
ON commerce_catalog.variant_prices (
    organization_id,
    variant_id,
    effective_at DESC,
    revision DESC
);
"""

SQL += r"""
CREATE TABLE commerce_catalog.suppliers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    code TEXT NOT NULL CHECK (
        code ~ '^[A-Z0-9][A-Z0-9_-]{0,79}$'
    ),

    name TEXT NOT NULL CHECK (
        char_length(btrim(name)) BETWEEN 1 AND 200
    ),

    email TEXT NOT NULL DEFAULT ''
        CHECK (char_length(email) <= 254),

    phone TEXT NOT NULL DEFAULT ''
        CHECK (char_length(phone) <= 50),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (organization_id, code)
);


CREATE TABLE commerce_catalog.variant_suppliers (
    organization_id UUID NOT NULL,

    variant_id UUID NOT NULL,

    supplier_id UUID NOT NULL,

    supplier_sku TEXT NOT NULL DEFAULT ''
        CHECK (char_length(supplier_sku) <= 128),

    lead_time_days INTEGER
        CHECK (lead_time_days BETWEEN 0 AND 3650),

    is_preferred BOOLEAN NOT NULL DEFAULT FALSE,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (
        organization_id, variant_id, supplier_id
    ),

    FOREIGN KEY (organization_id, variant_id)
        REFERENCES commerce_catalog.product_variants (
            organization_id, id
        ),

    FOREIGN KEY (organization_id, supplier_id)
        REFERENCES commerce_catalog.suppliers (
            organization_id, id
        )
);

CREATE UNIQUE INDEX preferred_variant_supplier_unique
ON commerce_catalog.variant_suppliers (
    organization_id, variant_id
)
WHERE is_preferred;

CREATE INDEX variant_suppliers_supplier_idx
ON commerce_catalog.variant_suppliers (
    organization_id, supplier_id
);
"""

SQL += r"""
CREATE TABLE commerce_catalog.product_media (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL,

    product_id UUID NOT NULL,

    object_key TEXT GENERATED ALWAYS AS (
        organization_id::TEXT
        || '/catalog/'
        || id::TEXT
    ) STORED,

    content_type TEXT NOT NULL CHECK (
        content_type IN (
            'image/jpeg',
            'image/png',
            'image/webp'
        )
    ),

    byte_size BIGINT NOT NULL
        CHECK (byte_size BETWEEN 1 AND 10485760),

    checksum_sha256 TEXT NOT NULL CHECK (
        checksum_sha256 ~ '^[0-9a-f]{64}$'
    ),

    alt_text TEXT NOT NULL DEFAULT ''
        CHECK (char_length(alt_text) <= 500),

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (
            status IN ('pending', 'ready', 'rejected')
        ),

    sort_order INTEGER NOT NULL DEFAULT 0
        CHECK (sort_order BETWEEN 0 AND 10000),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (organization_id, id),

    UNIQUE (object_key),

    FOREIGN KEY (organization_id, product_id)
        REFERENCES commerce_catalog.products (
            organization_id, id
        )
);

CREATE INDEX product_media_product_idx
ON commerce_catalog.product_media (
    organization_id, product_id, sort_order
);
"""

SQL += r"""
CREATE TABLE governance.catalog_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    organization_id UUID NOT NULL
        REFERENCES tenancy.organizations(id),

    actor_principal_id UUID,

    request_id UUID,

    event TEXT NOT NULL,

    entity_id UUID,

    details JSONB NOT NULL DEFAULT '{}'::JSONB,

    occurred_at TIMESTAMPTZ NOT NULL
        DEFAULT clock_timestamp()
);

CREATE INDEX catalog_events_org_time_idx
ON governance.catalog_events (
    organization_id, occurred_at DESC, id
);


CREATE FUNCTION governance.capture_catalog_change()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE
    v_new JSONB := to_jsonb(NEW);
    v_old JSONB := '{}'::JSONB;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        v_old := to_jsonb(OLD);
    END IF;

    INSERT INTO governance.catalog_events (
        organization_id,
        actor_principal_id,
        request_id,
        event,
        entity_id,
        details
    )
    VALUES (
        (v_new ->> 'organization_id')::UUID,

        NULLIF(
            current_setting('perodeai.audit_actor', TRUE),
            ''
        )::UUID,

        NULLIF(
            current_setting('perodeai.audit_request', TRUE),
            ''
        )::UUID,

        TG_TABLE_NAME || '.' || lower(TG_OP),

        COALESCE(
            (v_new ->> 'id')::UUID,
            (v_new ->> 'variant_id')::UUID,
            (v_new ->> 'product_id')::UUID
        ),

        jsonb_strip_nulls(
            jsonb_build_object(
                'previous_status', v_old ->> 'status',
                'new_status', v_new ->> 'status',
                'previous_version', v_old ->> 'version',
                'new_version', v_new ->> 'version',
                'variant_id', v_new ->> 'variant_id',
                'product_id', v_new ->> 'product_id',
                'attribute_id', v_new ->> 'attribute_id',
                'price_revision', v_new ->> 'revision',
                'supplier_id', v_new ->> 'supplier_id'
            )
        )
    );

    RETURN NULL;
END;
$function$;
"""

SQL += r"""
DO $block$
DECLARE
    v_table TEXT;
BEGIN
    FOREACH v_table IN ARRAY ARRAY[
        'categories',
        'products',
        'product_variants',
        'suppliers',
        'variant_suppliers'
    ]
    LOOP
        EXECUTE format(
            'CREATE TRIGGER touch_updated_at
             BEFORE UPDATE ON commerce_catalog.%I
             FOR EACH ROW
             EXECUTE FUNCTION platform.touch_updated_at()',
            v_table
        );
    END LOOP;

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
            'CREATE TRIGGER catalog_audit
             AFTER INSERT OR UPDATE ON commerce_catalog.%I
             FOR EACH ROW
             EXECUTE FUNCTION governance.capture_catalog_change()',
            v_table
        );
    END LOOP;
END;
$block$;


CREATE FUNCTION commerce_catalog.reject_price_mutation()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp
AS $function$
BEGIN
    RAISE EXCEPTION 'Price history is immutable'
        USING ERRCODE = '55000';
END;
$function$;


CREATE TRIGGER variant_prices_immutable
BEFORE UPDATE OR DELETE
ON commerce_catalog.variant_prices
FOR EACH ROW
EXECUTE FUNCTION commerce_catalog.reject_price_mutation();


REVOKE ALL ON ALL TABLES
IN SCHEMA commerce_catalog
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON governance.catalog_events
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;

REVOKE ALL ON ALL FUNCTIONS
IN SCHEMA commerce_catalog
FROM PUBLIC;

REVOKE ALL ON FUNCTION governance.capture_catalog_change()
FROM PUBLIC, perodeai_app, perodeai_tenant_operator;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("tenancy", "0002_business_management"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL),
    ]
