# Engineering status · 21 December 2026

See [the integration and intelligence checkpoint](#payment-fiscal-and-intelligence-readiness) and [remaining release milestones](#remaining-release-milestones) for the current position. Earlier entries record the evidence and limits at each checkpoint.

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

## Day 012 · tested locally

Audit repairs committed in `dcb44ac`. Accounting uses two forward-only migrations in backend/apps/accounting. Only the isolated test databases have received them. A fresh run passed 225 tests in 39.4s including seven analytics unit tests. A repeated run against already-consumed activation fixtures failed three single-use authentication cases. Recreate fixtures on a **new** test cluster for every full suite. After adding cutover and failure checks, nine targeted tests passed, including checkout/outbox rollback and readiness. OpenAPI validated with warnings fatal. Both operations.all_integrity_findings and commerce_finance.reconciliation returned zero rows. The streamed synthetic restore in runbooks/backup-and-recovery.md verified 76 tables, 52 journals and restored grants in 2.0s. This is not an offsite recovery test.

The approved opt-in policy starts when an owner posts an empty JSON object to `/api/v1/organizations/{id}/accounting/enable/`. Use a UUID Idempotency-Key for each command and keep it with the original payload until confirmed. Only owners manage accounts, adjustments, reversals and closed month ends. Owners and admins read books. Use accounts/, journals/, settings/ and trial-balance/ with limit and offset. Trial balance returns gross debit and credit as decimal strings, including zero accounts. The base currency and organization timezone govern posting. End-of-month close advances only, never into the current month. Journal lines use up to six decimal places for stock value. Full API contracts are in backend/openapi.yaml.

- New sales debit AR and credit SALES, with COGS against INVENTORY. Confirmed tenders clear AR into separate cash, mobile, card or bank accounts. Returns reverse net sales and only restocked cost. Refunds reduce the tender balance.
- Receipts debit inventory against uninvoiced goods and independent acquisition payables. Supplier invoices move GRNI to AP. Settlement clears AP. Supplier returns clear at actual valuation against supplier credits. Review any residual with the accountant.
- Transfers have no net valuation effect. Other stock changes use a clearing account pending documented reclassification. Free zero-value events produce no journal. Manual corrections use opposite lines linked to the original. Commercial corrections must originate in their domain.
- No automatic opening balances or historical backfill. Reconcile opening stock, outstanding obligations, customer balances and equity before enabling live books. Have an accountant review the chart, clearing accounts, opening entries and cutover. No foreign exchange or tax treatment is asserted.
- Before rollout capture and validate a restorable backup, review migration locks and scope preflight, run the same tests on PostgreSQL 16 and confirm alerting. Roll back the application only to a schema-compatible version. Pause writes on any unexplained discrepancy. Never remove posting triggers or reverse committed financial history to recover.

## Nine mandatory intelligence products · local baselines

Ledger and restore verification are in `54e8b16`. Insights are available under `/api/v1/organizations/{id}/insights/` to owners and admins. The first flow and a second isolation regression plus seven unit tests passed on synthetic data. In test_insights_flow.py a verified owner onboards, adds a branch employee, creates stock through purchasing, then accepts a TZS 50,000.25 recorded mobile tender. A rejected overpayment leaves stock and accounting intact. Replay leaves one payment, eight units and TZS 24,000 COGS. The report reflects one customer purchase, one attributed order and a recommendation to gather more history. No payment provider was contacted.

| Product | Tested baseline | Remaining acceptance work |
| --- | --- | --- |
| Sales and demand | Previous complete week, units and revenue, rolling held-out MAE | Evaluate by SKU and season against real history and stockout periods. Calibrate intervals. |
| Retention | Explicit 60-day inactivity flag with no-purchase abstention | Business-specific outcome windows, time-split precision and recall, intervention lift |
| Segmentation | Recency, frequency, monetary value and descriptive groups | Track cohort changes and outreach consent |
| Marketing | Recorded campaign spend, explicit single-sale attribution, ROAS and merchandise ROI | Validate attribution and net profitability against independent invoices |
| Inventory and price | Available stock, trailing cover, current unit margin and hypothetical 5% price change | Validate lead times, stockouts and elasticity. No automatic price changes. |
| Behavior | Consent-gated view and cart counts without identities | Governed journey sessions and retention windows |
| Sentiment | Swahili and English keywords, ambiguous or negated reviews abstain, text discarded | Evaluate labeled bilingual samples, topics and complaint recall |
| Channels and funnels | Campaign and channel totals, inconsistent counts flagged, unattributed orders separate | Reconcile source feeds and measure linked conversions |
| Shopping assistant | Read-only English and Swahili lookup using a literal product name or SKU, active catalogue, current prices and sellable stock | Shopper authentication, authorized comparisons, conversation and confirmed checkout tools |

GET overview/ returns descriptive-v1, quality flags and explanations. Amounts are strings. Customer, stock and channel lists are limited to 500 each with truncation flags. Forecast features use up to 371 completed local days, zero-fill internal gaps and exclude later returns. Day totals and customer/channel summaries use current net sale positions. Different units and missed uploads can distort aggregate unit counts. Treat every forecast as exploratory. No real-data evaluation, training, drift monitoring or validated accuracy yet.

POST events/ accepts consented views, carts, spend, completed-sale attribution or reviews with an Idempotency-Key. Submit only controlled non-personal campaign codes. POST assistant/ uses no external model or executable instructions. Events and dashboard reads are for authorized organization-wide staff only. The generated API now uses the intended drf-spectacular settings, with no development schema endpoint inside its own contract.

## 19 December · owner workspace and release evidence

The local dashboard builds on the baseline insights commit `d3ce64b`. Django serves a same-origin, dependency-free owner interface at `/` from backend/apps/portal/public. See frontend/README.md for the palette, measured contrast, layout, offline limits and browser test setup. The three text assets total under 23 KB before compression. Existing session and CSRF requirements apply to all private requests. Only the shell is public. CSP permits same-origin scripts and styles. The app clears tenant data before a switch and discards stale replies.

- Chromium 159 with a fresh profile passed sign-in, a recorded sale, trial balances, Swahili search, a 375 px viewport, tenant switching and sign-out. The dashboard shows cold-start evidence, feedback, channel performance and an available-stock table. Browser verification is opt-in through TEST_CHROME and TEST_CHROMEDRIVER. Run it only against disposable CI data.
- `node --check backend/apps/portal/public/app.js`, Ruff lint and formatting, `uv lock --check`, Django checks and schema generation with warnings fatal passed. The OpenAPI file compared byte-for-byte. `docker compose config --quiet` and Bash syntax checks on all workflow run steps passed. The scanner now extracts its executable inside a private enclosing directory. CI verifies ledger grants and source reconciliation as well as commercial SQL checks.
- Delivery remains local/tested. Production deployment, Docker execution, PostgreSQL 16 parity, real-data evaluation, payment-provider reconciliation, supervised operations and independent off-site recovery remain release gates. No recovered database or historical backup has been migrated, used for tests, reset or overwritten. The working Git identity was unset, so these commits use a one-command Codex identity.

Final fresh run on PostgreSQL 18.7 using Python 3.13 and DRF 3.18.3 passed **230 tests in 37.92 s** with the browser included. All nine SQL suites and scripts/database/restore_checks.sql passed. Commercial and journal discrepancies were both zero. A fresh streamed restore passed for 77 tables and 25 journals in 1.8 s. Both synthetic clusters stopped. The prior drill contained more journals because it used a longer-lived synthetic fixture.

### Earlier retail plan

Build a retry-safe catalogue-to-checkout workflow for the retail workspace, including product setup, stock receipt, customer selection and confirmed tender capture. First add catalogue command replay protection and verify conflicting retries across tenants. Continue with storefront and invoice workflows, governed shopping conversations and real-data evaluation for every baseline. Keep the external payment, regulatory, live database and deployment gates separate. No compliance or predictive reliability claim is warranted.

### Synchronization checkpoint

The workspace and browser regression are in `5fdaa33`, following `dcb44ac`, `54e8b16` and `d3ce64b` on approved main. The staged-index scan passed before every commit. On 19 December, a second scan passed immediately before `git push origin HEAD:refs/heads/main`. The push failed before authentication. HTTPS had no username provider, GitHub CLI had no verified login and SSH host verification failed. No remote update or hosted CI run was confirmed. The GitHub connector can create separate remote commits but cannot publish these exact local Git objects. Resume with an authenticated Git transport, recheck origin/main, scan the index again and use an ordinary fast-forward push. Verify remote SHA and workflow before staging. Do not force or rewrite history.

### 19 December · GitHub synchronization resumed

GitHub CLI authentication succeeded and the five commits through `82df45f` reached origin/main. Hosted run 50436755960 built the container but failed nine PostgreSQL 16 tests at deferred journal posting with SQLSTATE 42501. The restricted runtime cannot select ledger lines once the posting function returns. Migration accounting.0003 sets the balance trigger function to run as its owner with the existing fixed search path and private execution privileges. Added a privilege regression. Ten focused accounting, commercial and rollback tests passed locally on PostgreSQL 18.7.

## 19 December · retry-safe retail workspace

Hosted PostgreSQL 16 verification passed after `26ac8ac` in [run 50437082186](https://github.com/mwaceber/perodeai-commerce/actions/runs/50437082186). This supersedes the earlier authentication and hosted CI blockers.

The new `portal.0001_retail` migration adds a private, immutable command register and narrow entry points. The owner/admin forms use `/api/v1/organizations/{id}/retail/`. The existing domain commands retain responsibility for permissions, inventory, checkout, outbox events and opt-in journals. Product setup and checkout each run as a single transaction with the command result. Checkout compares the accepted price of every line and the confirmed amount against the authoritative sale. Tenders record operator-confirmed funds only. No payment provider or recovered database was contacted by these tests.

The replay boundary is organization, actor and UUID. A different action or normalized payload under a committed key is rejected. A resolver acquiring the organization lock before a delayed request permanently closes its key. The browser stores an opaque pending key without form data. See frontend/README.md for recovery and workflow limits. Existing low-level catalogue endpoints have no new replay guarantee. Use the retail product command for this workflow.

Focused cases include concurrent duplicate creation and checkout, cross-organization and employee denial, mismatched actor headers, duplicate SKU rollback, altered amounts, missing confirmation, receipt replay, late delivery, conservation and a dropped response after mobile checkout. A fresh browser session on a different device cannot recover the local pending key. Reconcile first.

Local verification on a new socket-only PostgreSQL 18.7 fixture passed **233 tests in 40.87 s**, including Chromium 159 with TEST_CHROME and TEST_CHROMEDRIVER. Browser checkout of two units at TZS 1,234.125 yielded TZS 2,468.25. After a simulated lost success response and reload, recovery returned the original receipt, one sale and two remaining units. The previous browser assertion for payment count was inconclusive because the request omitted the sale ID. The new test below queries the actual sale. Django check and migration drift, OpenAPI validation and byte comparison, both JavaScript syntax checks, Ruff, nine SQL suites and restore_checks.sql passed. Commercial and finance discrepancy counts were both zero. Synthetic restore verified 78 tables and 29 journals in 1.9 s. Both clusters stopped. Deployment still requires backup validation and review of all unapplied migrations in order.


## 19 December · supplier deliveries, customer search and split checkout

The prior retail release `e7c1520` passed [hosted CI](https://github.com/mwaceber/perodeai-commerce/actions/runs/50437747660). This increment adds `portal.0002_supplier_and_split`. It preserves existing command keys and the single-payment format. Review the migration after `portal.0001_retail` and `procurement.0004_commercial_guards` on a backed-up staging copy before any deployment. The recovered database remains untouched.

- Owner/admin POST `retail/lookup/` searches names and references inside one organization. Queries travel in the body. Tests cover literal wildcard characters, 104 customers, pagination, unauthorized access and foreign order IDs.
- `retail/supplier-receipts/` sends quantities, eligible lots, delivery reference and optional landed expenses through procurement. Concurrent duplicates share one result. Over-receipt, duplicate delivery references and changed retries are rejected. The 375 px Chromium workflow loses the response after receiving two of five with freight and verifies three outstanding after recovery.
- `retail/checkout/` accepts 1–20 confirmed payments totaling the authoritative sale exactly. Tests check changed prices, amount errors, missing references, concurrent retries, and rollback of the sale, first payment, journals and stock when the second reference conflicts. Chromium selects a searched customer, catches a TZS 0.01 shortfall, loses the successful response and reloads. Recovery verifies one sale, two units left, TZS 2,000 mobile money and TZS 468.25 cash against the recovered sale ID.
- The only persistent recovery data is a scoped key. Keep the same browser and business for resolution. Use independent provider records for reconciliation. No provider was contacted.

### Verification and next release gates

From `backend/` on a disposable socket-only PostgreSQL 18.7 fixture with CI flags and matching Chromium and ChromeDriver, `python -m pytest -q tests/integration/test_retail.py tests/integration/test_workspace_browser.py` passed 7 tests. After additional isolation and reconciliation assertions, `python -m pytest -q --tb=short` on a fresh cluster passed **236 tests in 41.90 s**. The following checks also passed.

- `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py spectacular --api-version v1 --validate --fail-on-warn` with byte comparison to the committed contract.
- `ruff check .`, `ruff format --check .`, `node --check apps/portal/public/app.js` and `node --check apps/portal/public/retail.js`.
- Nine SQL security suites and `scripts/database/restore_checks.sql`. Both `operations.all_integrity_findings` and `commerce_finance.reconciliation` returned zero rows. The synthetic `scripts/database/restore_drill.py` verified 78 tables, 33 journals, role grants and reconciliation in 1.8 s. Both clusters stopped.

Local verification is complete. Require the repository index scan (`python3 scripts/ci/scan_secrets.py`) before publication and check hosted PostgreSQL 16 CI on the pushed SHA. Staging and production remain unverified. Keep provider settlement and supervised recovery of real backups as separate release gates.

## Supplier invoices and payable reconciliation

19 December 2026. The previous retail release `db7500b` passed [hosted PostgreSQL 16 CI](https://github.com/mwaceber/perodeai-commerce/actions/runs/50438894098).

- **Review** uses a tenant-scoped owner/admin query with 25 deliveries per page, business-local overdue dates and totals across all matches. The panel checks individual costs, charged expenses, payments and credits against the reported balances. Independent freight stays out of the supplier invoice. A signed, optional per-invoice statement comparison stays in memory.
- **Posting** reuses procurement and opt-in accounting. One invoice matches one receipt. Partial payments require verified funds and credits require an existing purchase return. A payment or credit against a changed position fails even when its amount still fits. See [workspace operations](../frontend/README.md#review-and-reconcile-supplier-bills).
- **Recovery** uses one actor, organization and UUID across retail operations. The resolver returns the original result or seals an unused key. A replay returns the balance at posting. Check current entries before any new transaction, especially cash without a voucher reference. This feature does not import statements, initiate transfers, confirm settlement externally or collect a supplier refund.
- **Database** migration `portal.0003_payables` adds restricted review and command functions. It validates a wider action constraint before retiring the old one and leaves existing rows and fingerprints intact. Review the table lock and test a validated backup before deployment. For rollback pause posting, return to a compatible application build and leave financial history and the widened schema in place. Resolve pending payable keys with a compatible client. No recovered data was used.

### Verification on isolated fixtures

From `backend/`, `python -m pytest -q tests/integration/test_retail.py tests/integration/test_workspace_browser.py` passed 9 focused tests. After adding local-date reporting, entry cross-checks and the statement comparison, a fresh socket-only PostgreSQL 18.7 cluster passed **238 tests in 47.35 s** with `python -m pytest -q --tb=short`. The mobile Chromium test at 375 px dropped each successful invoice, mobile payment and credit response, resolved all three, and checked a TZS 12,000 recoverable and a TZS 0.01 statement difference. Integration tests cover authorization, tenant boundaries, mismatched costs, concurrent retries, stale balances, reference conflicts, limits and late delivery.

`ruff check .`, `ruff format --check .`, Node syntax checks for app.js, retail.js and payables.js, Django system checks and migration drift passed. Validated OpenAPI generation with warnings fatal matched `backend/openapi.yaml` byte for byte. All nine SQL security suites and `scripts/database/restore_checks.sql` passed. Commercial integrity and finance reconciliation each returned zero findings. The synthetic restore drill verified 78 tables, 41 journals and role grants in 1.9 s. Both test clusters stopped. The publishing checks are `git diff --cached --check`, the full index scan via `python3 scripts/ci/scan_secrets.py`, a fast-forward push to main and hosted CI verification on the pushed SHA.

## Commercial operations workspace

19 December 2026. The prior supplier billing release `49999ee` passed [hosted PostgreSQL 16 CI](https://github.com/mwaceber/perodeai-commerce/actions/runs/50440050507). The [workspace guide](../frontend/README.md#commercial-operations) covers the owner/admin panels and their operating limits.

| Area | Implemented and locally exercised |
| --- | --- |
| Purchasing | Supplier contacts, active status and terms, product selection, multi-line draft orders, approval, placement, cancellation, short close and physical supplier returns. The existing receipt and credit note screens remain separate from physical returns. |
| Customers | Create and edit customer records, opt in or withdraw loyalty membership, review purchase count, last purchase, spend and amount due. Membership changes are versioned. No monetary reward, automatic discount or marketing consent is inferred. |
| People | Branch creation and editing, email invitations, cancellation, employee role and scope changes, membership revocation, role permission lists, activation and invitation acceptance. Permissions continue to use the existing role model. Staff and analysts have no general owner dashboard access. |
| Inventory | Transfers, valuation-aware adjustments, physical lot counts and count history. A reviewed change in on-hand stock rejects the submission. Matching counts create an audit record without a stock movement. |
| Sales | Customer-specific, unpaid completed sales, printable commercial invoices, receivables and refund lists, partial collections, restocking decisions and refunds against original tenders. A conflicting price or position stops posting. No payment processing, tax computation, interest policy or fiscal certification. |
| Accounting | Period income and trial movements, balance sheet through a selected date, cash and settlement movements and drill-down journal lines. Statements cover posted books only. The cash view includes clearing and is for operational reconciliation. |

### Transaction and deployment notes

- `portal.0004_operations` adds an immutable tenant-scoped customer review history and restricted read/write functions. It widens the existing command check after validating the superset. All prior keys and results remain. Review migration lock duration on a backed-up staging copy. The recovered database was never used.
- `retail/register/` and 22 write paths under `retail/operations/` are documented in OpenAPI. Comparing the generated contract to the parent found 23 added paths and all 146 prior paths and methods retained. The commercial writes share the retail actor, tenant and UUID namespace, require review confirmation and use the same resolver. Preserve pending keys and schema on application rollback. Resolve in-flight work with a compatible client before disabling the new entry points.
- Only a newly committed invitation triggers email delivery. One-time credentials stay outside the replay result. A provider failure after commit requires checking pending invitations and cancelling and reissuing if necessary. Activation and membership acceptance retain the existing single-use token semantics. No external mail service, provider or recovered database was contacted.
- No new credit terms are imposed. Choosing invoice on account completes a sale to a named customer with no initial tender. Stock and opt-in accounting post through the sales engine. The invoice uses the receipt number and current customer details. Production still requires provider reconciliation, regulatory review and supervised cutover.

### Commercial verification

On a fresh isolated PostgreSQL 18.7 cluster, `python -m pytest -q --tb=short` passed **242 tests in 120.91 s**. The 375 px Chromium flow recovered a lost supplier response, created and approved an order, received stock, returned goods, counted a lot, enrolled a customer, added a branch, issued an unpaid invoice, collected it, returned and refunded it and opened statements and journals. Separate integration tests cover concurrent commands, stale counts, replay seals, duplicate invitation suppression in the memory email backend, cross-tenant denial and accounting reconciliation.

`ruff check .`, `ruff format --check .` (164 files), `node --check` on all workspace scripts, Django system checks, migration drift and OpenAPI validation with byte comparison passed. Nine SQL security suites and restore checks passed. Both discrepancy queries found zero rows. The synthetic restore drill verified 79 tables, 45 journals, role grants and reconciliation in 3.5 seconds. The test and restore clusters stopped.

After adding invitation activation and acceptance, `python -m pytest -q tests/integration/test_workspace_browser.py tests/unit/test_portal.py` passed **2 tests in 32.86 s** on the isolated fixture. The browser created an invitation, activated a synthetic account and joined the intended organization. No live email or provider verification is implied. Local verification covers implementation and automated tests. Staging and production remain unverified.

## Digital storefront and order operations

Started at `f9b801c` on approved main. [Operating instructions, rollback, provider contracts and Tanzanian fiscal sources](runbooks/storefront.md) cover this pilot. The recovered database was untouched. No live merchant or tax service was called. Staging and production remain unverified.

- `portal.0005_store` introduces private tenant tables with forced RLS, restricted functions, immutable status and settlement history, and guest campaign events in the aggregate analytics function. Owner publication starts disabled. One warehouse supplies each business store. Owners and admins can review orders and campaigns. The versioned OpenAPI contract adds 13 paths and retains all prior 169 paths and methods.
- The mobile shop supports search, a tab-scoped cart, pickup or delivery, confirmed order requests and status checks by random ticket. The server checks offer, quantity, price, currency and total. Acceptance rechecks the sale, consumes inventory and creates a receivable through the existing domain services. Posting follows the existing owner opt-in. Requests can be declined. Accepted sales use existing returns and refunds. Staff writes use the shared retry register and resolver.
- Campaign links support opt-in visit and cart counts, spend and accepted-sale conversion with net revenue. Both dashboards read the events. Measurements depend on consent and network delivery. All nine intelligence products remain subject to the qualification gates below.
- ClickPesa is an optional single-merchant deployment adapter for whole-TZS mobile-money and bank collections. Verification is initiated by staff. Statement matching automates checks against posted payments and reports exceptions after manual import. No continuous bank feed, reversal automation or fee journals. External fiscal references can be recorded once. Statutory review covers Mainland receipt and VAT invoice requirements. Live issuance, applicable rates and compliance remain unverified.

### Storefront verification

On fresh synthetic PostgreSQL 18.7, `python -m pytest -q --tb=short` passed **248 tests in 65.94 s** including loopback Chromium. Tests cover tenant denials, concurrent acceptance, changed prices, cancellation, duplicate submissions, unpaid handover, both simulated collection channels, mismatches, duplicate statements and campaign consent. After strengthening the bill recovery and first-product contrast regressions, `python -m pytest -q tests/integration/test_store.py tests/unit/test_portal.py` passed **7 tests in 7.46 s**. The 375 px browser published a synthetic store, created a campaign, recovered a lost order response across reload and observed acceptance. Simulated bill creation followed by a lost response recovered one remote bill.

`ruff check .`, `ruff format --check .` (168 files), `node --check` on all portal scripts, Django checks, migration drift, `manage.py spectacular --api-version v1 --validate --fail-on-warn` and byte comparison passed. All nine database security suites and restore checks passed. Both integrity and journal reconciliation returned zero rows. `scripts/database/restore_drill.py` verified 85 tables, 45 journals, grants and reconciliation in 1.9 seconds. Both synthetic clusters stopped. Run the production image smoke test in hosted CI.

## Payment, fiscal and intelligence readiness

21 December 2026 · Started on approved main at `ba57e94`. Changes are locally tested against disposable data. Recovered PostgreSQL was untouched. No live credentials, real payments, tax submissions, merchant data sets or production deployments were used.

- `portal.0006_reconciliation` adds forced-RLS, immutable status records and a release guard. Authorized operators can recheck a page of billed collections. The server queries the provider outside the posting transaction, matches identifiers, currency and amount and preserves terminal reversals. A confirmed full return credit lets an owner record an already-executed reversal against its original payment. Partial chargebacks, genuine bank discrepancies and fee accounting require independent review. Batch checking is operator-started. Continuous feeds and outbound refunds remain disabled.
- The fiscal VAT workpaper uses original sale lines and staff-supplied inclusive VAT. It detects missing details, repeat references, credit adjustments, duplicate lines and incorrect totals. See [provider and fiscal preparation](runbooks/storefront.md) for primary sources and deployment gates. No automatic rates, taxpayer verification, TRA serial allocation or issuance.
- `insights.0002_qualification` extends the authorized snapshot with purchase cadence, disjoint retrospective features and outcomes, sales variability, supplier lead times, consenting campaign journeys and review topics without raw feedback. [Evaluation and rollout](runbooks/qualification.md) documents every product, metric, fallback and limitation. The dashboard shows the nine evidence counts, per-product explanations, quality flags and review suggestions. No automatic marketing, purchasing, pricing or checkout.
- New local capabilities include weekday forecasting with time-ordered comparisons and error monitoring, retention holdout precision and recall, peer RFM scores, campaign budget reviews, stock buffers and price scenarios, ordered cart progression, bilingual complaint topics, channel contribution and a tenant-grounded follow-up search. The assistant hands an SKU to the authorized checkout filter. A user still selects the correct lot and confirms the sale.
- English and Swahili are available through the language link. Tested areas include mobile storefront comparison and cart, staff insights, follow-up search and checkout handoff. Remaining work includes translation of specialist forms, error messages and accessibility copy, plus native-speaker review. The current assistant supports bounded comparisons and search, with no open-ended model or customer profiling.
- Production startup rejects incomplete live collection settings. API responses discourage caching, restrict cross-origin reuse and deny unused device capabilities. CI checks JavaScript syntax, asset inclusion and container smoke startup. Aggregated insights logs track evidence gaps. Deployment, realistic load, independent backup recovery and approved merchant pilots are still outstanding.

### Integration evidence

`python -m pytest -q tests/integration/test_store.py tests/integration/test_insights_flow.py tests/unit/test_insights.py tests/unit/test_portal.py tests/integration/test_workspace_browser.py` passed **32 tests in 25.25 s**. Both simulated channels reconciled TZS 50,000 debit and credit after full reversal, including retry and late-success handling. The 375 px Chromium journey exercised language switching, interrupted order recovery, nine evidence panels and the handoff to an empty checkout. Ten labeled English and Swahili phrases test the review rules. They provide no real-world accuracy estimate.

After refreshing the generated assistant description, `python -m pytest -q --tb=short` passed **266 tests in 64.22 s** on a fresh synthetic PostgreSQL 18.7 cluster. `ruff check .`, `ruff format --check .` (173 files), `node --check`, Docker asset list checks, Django system checks, migration drift and `manage.py spectacular --api-version v1 --validate --fail-on-warn` with byte comparison passed. OpenAPI retains the previous 182 paths and methods and adds three paths. Nine SQL security suites and restore checks passed. Both reconciliation queries returned zero findings. The synthetic restore drill verified 87 tables, 53 journals, role grants and reconciliation in 1.9 seconds. Both clusters stopped.

**Next release gate** · Obtain approved isolated, representative merchant histories and labeled reviews for independent qualification. Confirm provider KYC and approved testing arrangements, tax adviser review and TRA access. Validate the payment channel, reversal timing, fee and statement agreement before enabling a live pilot. Staging and production remain unverified.

## Remaining release milestones

The Days 001–011 audit, opt-in ledger and representative commercial workflows have tested foundations. Stage A recovery still needs independent proof using an approved backup. Stages D–G have partial implementations. Staging and production remain unverified. The following sequence groups the remaining blueprint work by dependency, with acceptance evidence for each milestone.

| Stage | Remaining milestone | Evidence required |
| --- | --- | --- |
| D, G | Commercial pilot and role coverage | Validate the new operations against real staff responsibilities, branch-scoped workspaces, catalogue editing, opening balances, statement imports and provider evidence. Obtain business approval before introducing monetary loyalty benefits. |
| D | Storefront pilot | Exercise delayed delivery, partial returns, multi-lot availability, interrupted networks, shared-IP throttling and consent on representative devices. Validate publication scope and operational support for lost tickets. |
| D, F | **Next – Tanzanian payments and governance** | Validate provider callbacks and settlement, reversals, cash and bank matching, TZS rounding and invoice rules. Verify applicable fiscal, privacy and data-retention obligations before claiming compliance. Review opening balances and accounting cutover with the owner and accountant. |
| E | Qualify all nine intelligence products | Run each independent check in [the qualification matrix](runbooks/qualification.md). Validate data quality, consent and tenant-specific features. Compare versioned baselines on appropriate real holdouts, backtest time series, report uncertainty, monitor drift and cost, define retraining and retain transparent low-data fallbacks. Require approval for business actions. |
| F | Harden deployment and recovery | Verify isolation, encryption, secrets, retention, redaction, private networking, TLS, capacity, CI/CD, metrics and alerts. Demonstrate automated backups, an approved independent restore, rollback and incident response within agreed recovery targets on affordable infrastructure. |
| G | Finish the bilingual experience | Test all staff and shopper paths in English and Swahili on mobile and desktop with keyboard, reduced motion, accessible contrast, low bandwidth and interrupted connectivity. Explain recommendations and controls in the interface. |
| H | Integrated acceptance | Exercise the full 15-step blueprint journey from registration through authorized purchasing, sale, payment, journals, customer history, intelligence and recommendations to audit. Include cross-tenant denials, concurrency, failure recovery, security and load tests. |
| I | Staging, pilot and production decision | Migrate a protected representative copy, run deployment smoke tests, reconcile results and validate support procedures. Record pilot feedback, remaining risks, approvals and release evidence before production rollout. |

The intended outcome is a mobile-first operating system for Tanzanian SMEs that connects commerce, customer relationships and reconciled books to understandable decisions about demand, retention, marketing, stock and pricing. A bilingual shopping assistant should help customers buy from the correct business using authorized, current information. Keep regional expansion configurable and measure usefulness and affordability in pilots.

## Release work from e72f8e8

The active branch adds PostgreSQL 16 rehearsal tooling, sale-date summaries
with receipt and stock evidence, partial credit checkout, session idle expiry,
password recovery and authenticator enrollment. Read [the current evidence
record](../PROGRESS.md), [release register](release-gates.md), [authenticator
rollout](runbooks/authenticator.md) and [container rehearsal](runbooks/container.md)
before upgrading. Keep live payment and fiscal issuance off. No production
decision has been made. The proposed Shopify pilot remains separate.
