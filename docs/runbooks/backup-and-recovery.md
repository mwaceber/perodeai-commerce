# PostgreSQL backup and recovery

## Synthetic restore drill

Use a trusted local PostgreSQL fixture containing both CI tenant records and
posted journals. Run when tests and schema changes are idle. No private
environment file is needed. Example from the repository root for a fixture
on the indicated socket and port, using the backend's locked Python environment.

```sh
PERODEAI_SYNTHETIC_FIXTURES=1 PGHOST=/tmp/perode-pg PGPORT=55197 \
PGDATABASE=perodeai_commerce PGUSER=perodeai_admin \
backend/.venv/bin/python scripts/database/restore_drill.py
```

The source must use a Unix socket only. Its directory must be owned by the
caller, mode 0700, named `/tmp/perode-pg` or `/tmp/perode-pg-<alphanumeric>`,
and contain its cluster in `data/`. Use matching PostgreSQL client and server
tools under `/usr/lib/postgresql/<major>/bin`. The server binaries can also be
unpacked under the same relative path inside the private fixture directory.
Use only binaries and fixture state that you trust. Local socket trust is
confined to this single-user test environment.

The drill exports a read-only snapshot, compares counts and ordered SHA-256
row digests for all application tables, and pipes a custom-format logical
dump into a fresh, socket-only cluster. It restores role definitions without
passwords, preserves grants, checks the foundation privileges, financial RLS,
posting constraint trigger, per-journal balance and commercial reconciliation.
It stops its own target and leaves the private directory in place. It does
not remove databases or write an archive. A lock timeout means a conflicting
schema operation may still be running. Wait for it to finish and retry with
a new target. A stopped partial target is unsuitable for recovery.

The drill verifies these fixture records only. It does not validate any
previously recovered database, encrypted archive, point-in-time recovery,
production throughput or recovery-time objective.

## Operating backups

1. Agree on maximum tolerable data loss and downtime with the business owner.
   Record the backup frequency, retention, storage location, key custodian,
   recovery operator and escalation contact. Keep production administration
   separate from the runtime and worker identities.
2. Use a dedicated backup job with read access to every tenant and protected
   table. On a private runner, stream `pg_dump -Fc` and a separate
   `pg_dumpall --roles-only --no-role-passwords` through approved authenticated
   encryption to separate uniquely named objects. Use verified database TLS,
   secret injection and shell pipeline failure handling. Never log credentials,
   row contents or archives. For point-in-time recovery, additionally retain
   physical base backups and a continuous, monitored WAL archive.
3. Store encrypted objects off-machine with restricted deletion and an
   immutable retention window. Keep decryption keys separately and test key
   recovery. Record the source identifier, UTC snapshot time, PostgreSQL and
   extension versions, migration revision, application digest, byte counts
   and ciphertext SHA-256 in a signed manifest. Verify the uploaded bytes.
   Alert on backup age, missed runs, checksum failures and WAL gaps.
4. Periodically restore a selected offsite archive to an isolated network
   with outbound mail, payments, webhooks and background workers disabled.
   Verify the signature and checksums before decrypting. Inspect the role
   definitions and database ownership with a trusted operator. Use a clean
   cluster with the matching bootstrap grantor, recreate approved roles and
   memberships, and restore with `pg_restore --exit-on-error --create`
   against the maintenance database. Do not use a cleaning or overwrite flag.
   Recover secrets separately through the authorized vault.
5. Verify schema versions, ownership, grants and tenant separation. Compare
   source-at-snapshot counts and financial totals. Run
   `scripts/database/restore_checks.sql` with error-stop enabled for this
   accounting schema. Reconcile stock, payments, returns, payables, journals
   and outbox state against source records and payment-provider evidence.
   Record restore duration, recovered cutoff and failed checks. Do not use
   synthetic test fixtures or mutation tests on restored customer data.

## Incident and rollback

Pause writes and consumers, preserve the affected cluster and logs, and
identify the last verified recovery point. If a secret was exposed, revoke
access, rotate affected credentials and signing keys, invalidate sessions as
needed and review access logs. Protect previous backup decryption keys under
restricted custody until re-encryption has been verified.

For a code-only incident, deploy the previous verified image only when the
current schema is backward compatible. For a failed migration, inspect applied
versions and transaction state. Prefer a tested forward correction. Never
fake migrations, rewrite posted journals or restore over the only copy.
For data recovery, validate a new cluster as above, account for changes after
the recovery point and obtain approval for production cutover. Keep the old
cluster isolated. Resume one writer, then workers after checking external
payment and outbox deduplication. Monitor error rates, lock waits, queue age,
dead letters, inventory differences and trial balances. If checks regress,
pause writes again and preserve both timelines before another change.
