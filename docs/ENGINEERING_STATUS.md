# Engineering status · 18 December 2026

## Recovery and release gates

Started clean on approved main at `1f09802`, tracking origin/main. Django 5.2 and DRF on Python 3.13, schema-based modular monolith, PostgreSQL stored procedures and versioned REST. Compose provides PostgreSQL 16 on loopback port 5433 and a named volume. Docker socket access was denied even outside the sandbox. The configured runtime connected with a read-only migration listing. All 33 original migrations through procurement.0003 were applied. No migrations, fixtures or commercial writes were run against recovered data. Local recovery directories exist under the owner's home and legacy project path. Contents and the recovered backup's restorability have not been verified.

## Bounded audit of Days 001–011

| Day | Evidence and finding | Impact and resolution |
| --- | --- | --- |
| 001 | compose.yaml, backend/uv.lock, .github/workflows/backend-ci.yml, scripts/ci and tracked example templates. High. The index contained credential-like literals. | Exposure if reused. Cleared template values, generated masked ephemeral CI inputs, added an index scan and recovery-file exclusions. Rotate any values ever used and review history. No history rewrite. |
| 002 | infrastructure/postgres/bootstrap and migrations/day003 separate NOLOGIN owner, migrator, operator, worker and runtime. tests/security/database/test_foundation.sql checks schema ownership and grants. | Fresh synthetic roles verified. Recovered grants and backup ownership still require a separate operator review. |
| 003 | High. apps/tenancy/context.py accepted manual transactions. SET LOCAL tenant state could outlive the service savepoint. | Reject autocommit off and nested calls. test_tenant_services.py covers both and RLS tenant switching. |
| 004 | High. Locked DRF 3.16.1 returned five pip-audit advisories. | Updated only DRF to 3.18.3 and checked uv.lock. Production requires explicit hosts and database TLS. WSGI smoke and private network guidance in runbooks/container.md. |
| 005 | apps/accounts and test_authentication.py exercise account activation, Argon2, session versions, rate limits, CSRF and reset. | Disposable login fixtures change state. Run integration tests on fresh isolated clusters only. |
| 006 | Medium. day003/002_entities.sql allowed an operator to add a staff member with an arbitrary scope. | tenancy.0003 rejects new invalid scopes. Test operator insertion. Before validation count historical memberships outside all/assigned and investigate any hits. No automatic edits. |
| 007 | apps/catalog and test_catalog.py cover variants, status transitions, versioned pricing, supplier and role checks. | Catalogue creation still lacks general replay protection. Avoid blind retries. |
| 008 | High. An existing empty lot could accept positive adjustments after product or variant archive. | procurement.0004 guards inbound stock movements. test_inventory.py exercises both archive paths. Ledger, reservations and valuation remain authoritative. |
| 009 | apps/sales and test_sales.py cover customer records, receipt numbering, partial and mixed tenders, return credits, refunds and COGS. | Internal tender records require external evidence. No gateway verification, tax or fiscal invoicing claim. |
| 010 | apps/integrity/transactions.py and test_integrity.py cover durable transactions, bounded retries, duplicate payload conflicts, concurrent reservations, compensations, outbox failure and dead-letter recovery. | SQL reconciliation passed on synthetic data. Load capacity and live settlement remain unverified. |
| 011 | Procurement confirmed by be4a5ec and ADR-009. High test blocker. All ten procurement tests returned 405 using the supplier list route. Medium. Count units could be ordered fractionally and inactive suppliers could receive new commitments. | Use suppliers/create/ with a code. Guard quantities and supplier status while allowing existing receipt and settlement. test_procurement.py covers receipts, expenses, payables, credits, role restrictions and concurrency. |

Backend paths above are relative to backend/. The initial isolated run had **196 passed and 10 failed**. Focused tenant, inventory and procurement checks passed 37/37 after fixes. Nine security SQL files passed with ON_ERROR_STOP on PostgreSQL 18.7. CI still targets version 16. The CI image build and hosted workflow have not been observed. See runbooks/container.md for scan and deployment checks.

## Verification procedure

Use a new socket-only disposable cluster with no recovered volume attached. Bootstrap 001–003, apply the five Day 003 files with their aggregate checksum and provision worker 004. Use the migrator for Django migrations, app role for pytest, and synthetic CI fixtures only. The workflow documents flags. Never set CI flags on the development database or source a private environment for tests.

- From backend run `uv lock --check`, `ruff check .`, `ruff format --check .`, `python manage.py check` and `python manage.py makemigrations --check --dry-run`.
- Run `python -m pytest -q` with gated CI fixtures. Run every file in tests/security/database via psql with ON_ERROR_STOP. Require no rows from operations.all_integrity_findings.
- Run `python manage.py spectacular --api-version v1 --validate --fail-on-warn --file openapi.yaml`. Review contract changes.
- Audit a locked runtime export using `pip-audit --no-deps --disable-pip -r <export>`. No known vulnerabilities returned after the update. Run `python3 scripts/ci/scan_secrets.py` on the full staged index before every commit. This does not inspect repository history.

## Current scope

Local verification only. No staging or production approval. Day 012 accounting and the nine intelligence products are tracked below as their verification completes. Frontend work depends on tested backend contracts and the business workflow.
