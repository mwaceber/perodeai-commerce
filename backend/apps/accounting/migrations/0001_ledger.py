from django.db import migrations

SQL = r"""
REVOKE ALL ON SCHEMA commerce_finance FROM PUBLIC;
GRANT USAGE ON SCHEMA commerce_finance TO perodeai_app;

INSERT INTO tenancy.role_permissions(role_code, permission_code)
VALUES ('owner','finance.manage'), ('owner','finance.read'), ('admin','finance.read');

CREATE TABLE commerce_finance.books (
    organization_id uuid PRIMARY KEY REFERENCES tenancy.organizations(id),
    currency text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    enabled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_through date,
    UNIQUE (organization_id, currency)
);

CREATE TABLE commerce_finance.accounts (
    organization_id uuid NOT NULL REFERENCES commerce_finance.books,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    code text NOT NULL CHECK (code ~ '^[A-Z0-9][A-Z0-9._-]{0,23}$'),
    name text NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 100),
    classification text NOT NULL CHECK (
        classification IN ('asset','liability','equity','revenue','expense')
    ),
    parent_code text CHECK (parent_code <> code),
    active boolean NOT NULL DEFAULT true,
    system boolean NOT NULL DEFAULT false CHECK (NOT system OR active),
    PRIMARY KEY (organization_id, code),
    UNIQUE (organization_id, id),
    UNIQUE (organization_id, code, classification),
    FOREIGN KEY (organization_id, parent_code, classification)
        REFERENCES commerce_finance.accounts (organization_id, code, classification)
);

-- Append once after successful execution. No pending command survives a failure.
CREATE TABLE commerce_finance.commands (
    organization_id uuid NOT NULL REFERENCES commerce_finance.books,
    idempotency_key uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid NOT NULL,
    action text NOT NULL,
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    result_id uuid NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (organization_id, idempotency_key)
);

CREATE TABLE commerce_finance.journals (
    organization_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    currency text NOT NULL,
    actor_id uuid NOT NULL REFERENCES identity.principals,
    request_id uuid,
    source text NOT NULL CHECK (length(source) BETWEEN 1 AND 64),
    source_id uuid NOT NULL,
    reference text NOT NULL CHECK (length(btrim(reference)) BETWEEN 1 AND 120),
    posting_date date NOT NULL CHECK (isfinite(posting_date)),
    posted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    reversal_of uuid,
    line_count integer NOT NULL CHECK (line_count BETWEEN 2 AND 100),
    PRIMARY KEY (organization_id, id),
    UNIQUE (organization_id, source, source_id),
    UNIQUE (organization_id, reversal_of),
    UNIQUE (organization_id, id, line_count),
    CHECK ((source = 'reverse') = (reversal_of IS NOT NULL)),
    CHECK (reversal_of <> id),
    FOREIGN KEY (organization_id, reversal_of)
        REFERENCES commerce_finance.journals (organization_id, id),
    FOREIGN KEY (organization_id, currency)
        REFERENCES commerce_finance.books (organization_id, currency)
);
CREATE INDEX finance_journal_dates ON commerce_finance.journals
    (organization_id, posting_date DESC, posted_at DESC, id);

-- Fixed numbered slots plus the deferred count prevent later line appends.
CREATE TABLE commerce_finance.lines (
    organization_id uuid NOT NULL,
    journal_id uuid NOT NULL,
    line_count integer NOT NULL,
    position integer NOT NULL CHECK (position BETWEEN 1 AND line_count),
    code text NOT NULL,
    debit numeric NOT NULL,
    credit numeric NOT NULL,
    PRIMARY KEY (organization_id, journal_id, position),
    FOREIGN KEY (organization_id, journal_id, line_count)
        REFERENCES commerce_finance.journals (organization_id, id, line_count),
    FOREIGN KEY (organization_id, code)
        REFERENCES commerce_finance.accounts (organization_id, code),
    CHECK ((debit > 0 AND credit = 0) OR (credit > 0 AND debit = 0)),
    CHECK (debit < 1e24 AND credit < 1e24
           AND round(debit,6) = debit AND round(credit,6) = credit)
);
CREATE INDEX finance_account_lines ON commerce_finance.lines (organization_id, code);

CREATE FUNCTION commerce_finance.check_journal() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM commerce_finance.lines
        WHERE organization_id = NEW.organization_id AND journal_id = NEW.id
        HAVING count(*) = NEW.line_count AND count(DISTINCT code) > 1
            AND sum(debit) = sum(credit)
    ) THEN
        RAISE EXCEPTION 'Incomplete or unbalanced journal' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END $$;

CREATE CONSTRAINT TRIGGER balanced_journal AFTER INSERT ON commerce_finance.journals
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION commerce_finance.check_journal();

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['books','accounts','commands','journals','lines'] LOOP
        EXECUTE format('ALTER TABLE commerce_finance.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE commerce_finance.%I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY finance_owner ON commerce_finance.%I
                        TO perodeai_owner USING (true) WITH CHECK (true)', t);
        IF t IN ('commands','journals','lines') THEN
            EXECUTE format('CREATE TRIGGER immutable BEFORE UPDATE OR DELETE
                ON commerce_finance.%I FOR EACH ROW
                EXECUTE FUNCTION commerce_sales.reject_mutation()', t);
        END IF;
    END LOOP;
END $$;

CREATE FUNCTION commerce_finance.authorize(
    actor uuid, session_version uuid, org uuid, request uuid, permission text
) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE role_name text;
BEGIN
    role_name := tenancy.require_customer_org_role(actor, session_version, org, request);
    IF NOT EXISTS (
        SELECT FROM tenancy.role_permissions
        WHERE role_code = role_name AND permission_code = permission
    ) THEN
        RAISE EXCEPTION 'Finance access denied' USING ERRCODE = '42501';
    END IF;
END $$;

CREATE FUNCTION commerce_finance.post(
    org uuid, actor uuid, request uuid, kind text, entity uuid, ref text,
    posted date, denomination text, items jsonb, original uuid DEFAULT NULL
) RETURNS uuid LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    journal uuid;
    n integer := jsonb_array_length(items);
    inserted integer;
BEGIN
    IF NOT EXISTS (
        SELECT FROM commerce_finance.books b
        JOIN tenancy.organizations o ON o.id = b.organization_id
        WHERE b.organization_id = org AND b.currency = denomination
          AND b.currency = o.base_currency
          AND posted > coalesce(b.closed_through, '-infinity'::date)
          AND posted <= (clock_timestamp() AT TIME ZONE o.timezone)::date
    ) THEN
        RAISE EXCEPTION 'Currency or period unavailable' USING ERRCODE = '22023';
    END IF;
    INSERT INTO commerce_finance.journals
        (organization_id,currency,actor_id,request_id,source,source_id,
         reference,posting_date,reversal_of,line_count)
    VALUES (org,denomination,actor,request,kind,entity,ref,posted,original,n)
    RETURNING id INTO journal;

    INSERT INTO commerce_finance.lines
        (organization_id,journal_id,line_count,position,code,debit,credit)
    SELECT org, journal, n, i, a.code, (item->>'debit')::numeric, (item->>'credit')::numeric
    FROM jsonb_array_elements(items) WITH ORDINALITY AS x(item,i)
    JOIN commerce_finance.accounts a ON a.organization_id = org
        AND a.code = item->>'code' AND (a.active OR original IS NOT NULL);
    GET DIAGNOSTICS inserted = ROW_COUNT;
    IF inserted <> n THEN
        RAISE EXCEPTION 'Unavailable account' USING ERRCODE = '22023';
    END IF;
    RETURN journal;
END $$;

CREATE FUNCTION commerce_finance.customer_command(
    actor uuid, session_version uuid, org uuid, k uuid, operation text,
    data jsonb, request uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    previous commerce_finance.commands%ROWTYPE;
    result uuid;
    denomination text;
    today date;
    original uuid;
    items jsonb;
    cutoff date;
BEGIN
    PERFORM commerce_finance.authorize(actor,session_version,org,request,'finance.manage');
    SELECT * INTO previous FROM commerce_finance.commands
    WHERE organization_id = org AND idempotency_key = k;
    IF FOUND THEN
        IF (previous.actor_id,previous.action,previous.payload)
            IS DISTINCT FROM (actor,operation,data) THEN
            RAISE EXCEPTION 'Conflicting retry' USING ERRCODE = '23505';
        END IF;
        RETURN jsonb_build_object('id',previous.result_id,'replayed',true);
    END IF;
    SELECT base_currency, (clock_timestamp() AT TIME ZONE timezone)::date
        INTO denomination, today FROM tenancy.organizations WHERE id = org;
    IF operation <> 'enable' AND NOT EXISTS (
        SELECT FROM commerce_finance.books WHERE organization_id = org
    ) THEN
        RAISE EXCEPTION 'Enable accounting first' USING ERRCODE = '23505';
    END IF;

    CASE operation
    WHEN 'enable' THEN
        INSERT INTO commerce_finance.books (organization_id,currency)
        VALUES (org,denomination);
        INSERT INTO commerce_finance.accounts
            (organization_id,code,name,classification,system)
        SELECT org,code,name,classification,true FROM (VALUES
            ('CASH','Cash','asset'), ('MOBILE','Mobile money','asset'),
            ('BANK','Bank','asset'), ('CARD','Card clearing','asset'),
            ('AR','Customer receivables','asset'), ('INVENTORY','Inventory','asset'),
            ('SUPPLIER_RETURNS','Supplier return clearing','asset'),
            ('GRNI','Goods received, not invoiced','liability'),
            ('FREIGHT','Third party acquisition costs payable','liability'),
            ('AP','Supplier payables','liability'), ('CAPITAL','Capital','equity'),
            ('SALES','Net sales','revenue'), ('COGS','Cost of goods sold','expense'),
            ('STOCK_ADJUSTMENTS','Stock adjustments and clearing','expense')
        ) AS chart(code,name,classification);
        result := org;
    WHEN 'account.create' THEN
        IF data->>'parent_code' IS NOT NULL AND NOT EXISTS (
            SELECT FROM commerce_finance.accounts WHERE organization_id = org
            AND code = data->>'parent_code' AND active
        ) THEN
            RAISE EXCEPTION 'Invalid parent' USING ERRCODE = '22023';
        END IF;
        INSERT INTO commerce_finance.accounts
            (organization_id,code,name,classification,parent_code)
        VALUES (org,data->>'code',data->>'name',data->>'classification',data->>'parent_code')
        RETURNING id INTO result;
    WHEN 'account.status' THEN
        UPDATE commerce_finance.accounts a SET active = (data->>'active')::boolean
        WHERE a.organization_id = org AND a.code = data->>'code' AND NOT a.system
          AND NOT EXISTS (
            SELECT FROM commerce_finance.accounts b WHERE b.organization_id = org
            AND CASE WHEN (data->>'active')::boolean
                     THEN b.code = a.parent_code AND NOT b.active
                     ELSE b.parent_code = a.code AND b.active END
          )
        RETURNING a.id INTO result;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Invalid status transition' USING ERRCODE = '22023';
        END IF;
    WHEN 'post' THEN
        result := commerce_finance.post(org,actor,request,'post',k,data->>'reference',
            (data->>'posting_date')::date,data->>'currency',data->'lines');
    WHEN 'reverse' THEN
        original := (data->>'journal_id')::uuid;
        SELECT jsonb_agg(jsonb_build_object('code',l.code,'debit',l.credit,
            'credit',l.debit) ORDER BY l.position) INTO items
        FROM commerce_finance.journals j JOIN commerce_finance.lines l
          ON l.organization_id = j.organization_id AND l.journal_id = j.id
        WHERE j.organization_id = org AND j.id = original AND j.source = 'post'
            AND j.posting_date <= (data->>'posting_date')::date;
        IF items IS NULL THEN
            RAISE EXCEPTION 'Not reversible' USING ERRCODE = '22023';
        END IF;
        result := commerce_finance.post(org,actor,request,'reverse',k,data->>'reference',
            (data->>'posting_date')::date,denomination,items,original);
    WHEN 'close' THEN
        cutoff := (data->>'through')::date;
        UPDATE commerce_finance.books SET closed_through = cutoff
        WHERE organization_id = org AND cutoff < today
          AND cutoff > coalesce(closed_through, '-infinity'::date)
          AND extract(day FROM cutoff + 1) = 1;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Invalid month end' USING ERRCODE = '22023';
        END IF;
        result := org;
    ELSE RAISE EXCEPTION 'Unknown finance operation' USING ERRCODE = '22023';
    END CASE;

    INSERT INTO commerce_finance.commands
        (organization_id,idempotency_key,actor_id,request_id,action,payload,result_id)
    VALUES (org,k,actor,request,operation,data,result);
    RETURN jsonb_build_object('id',result,'replayed',false);
END $$;

CREATE FUNCTION commerce_finance.customer_read(
    actor uuid, session_version uuid, org uuid, resource text,
    page_size integer, page_offset integer, request uuid
) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE result jsonb;
BEGIN
    PERFORM commerce_finance.authorize(actor,session_version,org,request,'finance.read');
    IF page_size IS NULL OR page_size NOT BETWEEN 1 AND 100 OR page_offset < 0 THEN
        RAISE EXCEPTION 'Invalid page' USING ERRCODE = '22023';
    END IF;
    CASE resource
    WHEN 'settings' THEN
        SELECT jsonb_agg(b) INTO result FROM commerce_finance.books b
        WHERE organization_id = org;
    WHEN 'accounts' THEN
        SELECT jsonb_agg(r) INTO result FROM (
            SELECT id,code,name,classification,parent_code,active,system
            FROM commerce_finance.accounts WHERE organization_id = org
            ORDER BY code LIMIT page_size OFFSET page_offset
        ) r;
    WHEN 'journals' THEN
        SELECT jsonb_agg(r) INTO result FROM (
            SELECT id,actor_id,request_id,source,source_id,posting_date,posted_at,
                currency,reference,reversal_of,
                (SELECT jsonb_agg(jsonb_build_object('code',code,'debit',debit::text,
                         'credit',credit::text) ORDER BY position)
                 FROM commerce_finance.lines l
                 WHERE l.organization_id = org AND l.journal_id = j.id) AS lines
            FROM commerce_finance.journals j WHERE organization_id = org
            ORDER BY posting_date DESC,posted_at DESC,id LIMIT page_size OFFSET page_offset
        ) r;
    WHEN 'trial_balance' THEN
        SELECT jsonb_agg(r) INTO result FROM (
            SELECT a.code,a.classification,b.currency,
                coalesce(sum(l.debit),0)::text AS debit,
                coalesce(sum(l.credit),0)::text AS credit
            FROM commerce_finance.accounts a JOIN commerce_finance.books b USING (organization_id)
            LEFT JOIN commerce_finance.lines l USING (organization_id, code)
            WHERE a.organization_id = org GROUP BY a.code,a.classification,b.currency
            ORDER BY a.code LIMIT page_size OFFSET page_offset
        ) r;
    ELSE RAISE EXCEPTION 'Unknown finance resource' USING ERRCODE = '22023';
    END CASE;
    RETURN coalesce(result,'[]'::jsonb);
END $$;

REVOKE ALL ON ALL TABLES IN SCHEMA commerce_finance
    FROM PUBLIC, perodeai_app, perodeai_worker, perodeai_tenant_operator;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA commerce_finance
    FROM PUBLIC, perodeai_app, perodeai_worker, perodeai_tenant_operator;
GRANT EXECUTE ON FUNCTION
    commerce_finance.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid),
    commerce_finance.customer_read(uuid,uuid,uuid,text,integer,integer,uuid)
TO perodeai_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("procurement", "0004_commercial_guards"),
        ("tenancy", "0003_membership_scope"),
    ]
    operations = [migrations.RunSQL(sql=SQL)]
