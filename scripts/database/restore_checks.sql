-- Read-only checks on the restored fixture. Fail without exposing row data.
DO $verify$
BEGIN
    IF EXISTS (SELECT FROM operations.all_integrity_findings)
       OR EXISTS (SELECT FROM commerce_finance.reconciliation) THEN
        RAISE EXCEPTION 'Commercial reconciliation failed' USING ERRCODE = 'P1001';
    END IF;

    IF EXISTS (
        SELECT j.id
        FROM commerce_finance.journals j
        LEFT JOIN commerce_finance.lines l
          ON (l.organization_id, l.journal_id) = (j.organization_id, j.id)
        GROUP BY j.organization_id, j.id, j.line_count
        HAVING count(l.position) <> j.line_count
            OR count(DISTINCT l.code) < 2
            OR sum(l.debit) <> sum(l.credit)
    ) THEN
        RAISE EXCEPTION 'Ledger reconciliation failed' USING ERRCODE = 'P1002';
    END IF;

    IF NOT has_function_privilege(
        'perodeai_app',
        'commerce_finance.customer_command(uuid,uuid,uuid,uuid,text,jsonb,uuid)',
        'EXECUTE'
    ) OR EXISTS (
        SELECT FROM pg_class c
        CROSS JOIN unnest(ARRAY[
            'perodeai_app', 'perodeai_worker', 'perodeai_tenant_operator'
        ]) AS r(role_name)
        WHERE c.relnamespace = 'commerce_finance'::regnamespace
          AND c.relkind = 'r'
          AND (NOT c.relrowsecurity OR NOT c.relforcerowsecurity
               OR has_table_privilege(r.role_name, c.oid,
                                      'SELECT,INSERT,UPDATE,DELETE,TRUNCATE'))
    ) OR NOT EXISTS (
        SELECT FROM pg_trigger WHERE tgname = 'balanced_journal'
          AND tgrelid = 'commerce_finance.journals'::regclass
          AND tgdeferrable AND tginitdeferred AND tgenabled = 'O'
    ) THEN
        RAISE EXCEPTION 'Ledger security check failed' USING ERRCODE = 'P1003';
    END IF;
END
$verify$;
