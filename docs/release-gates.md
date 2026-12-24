# Commerce release register · 23 December 2026

**Hold.** Applies to the [working-tree verification record](../PROGRESS.md) based on `e72f8e8`. Each ID inherits the environment, commands and date there. PASS applies only to the stated local check. FAIL includes incomplete implementation or test coverage. BLOCKED names the owner of missing external evidence. N/A lists the trigger for reassessment. Engineering owns open code and test work before staging. Production requires a separate named reviewer and approval. No pilot data was used.

## Product and flow evidence

| ID | Local evidence | Disposition |
|---|---|---|
| C01 / F01 / T01 | test_business_management, test_authentication, test_access_matrix, workspace.cjs, store.cjs | FAIL · invitation, MFA, onboarding, branch cashier, sibling logout, stale read/write denial and delayed dashboard verified locally. Invitation-only registration follows ADR-003. Preview verified. First-shop recovery after a lost response passed in Chrome. Local tests cover client expiry during checkout, server logout before invoice print, stale invoice and offline report refusal, and revocation on simulated tab return. Verify actual device tab restoration, browser print previews and remaining export paths in staging. |
| C02 | test_manager_catalogue_request_owner_review_and_atomic_activation, test_branch_counter_payment_modes_recovery_and_reassignment, store.cjs | PASS · synthetic manager creation with owner approval. Cost, price, preferred supplier, unit, lot and warehouse verified. Same SKU across tenants, atomic conflict rollback, denied stale access and unchanged receipt after rename and price change. |
| F02 | test_rimz_trading_day_partial_cash_replay_return_and_refund, store.cjs | PASS · synthetic assigned manager delivery with lost response, recovery and outstanding quantity. Owner duplicate SKU disclosure opens the exact existing record. Browser coverage includes six language and engine combinations. Physical use remains gated. |
| C03 / T02 | test_procurement, test_operations, test_workspace_browser | PASS · local T02 browser interruption, reload and recovery, variance history, rejected transfer, scoped API and database reconciliation. |
| C04 / F03 / T03 | test_rimz_trading_day_partial_cash_replay_return_and_refund, test_partial_checkout_is_atomic_recoverable_and_requires_named_customer, test_workspace_browser | PASS · local T03, staff and manager branch scope, price changes, cash, split and named credit API, duplicate prevention, receipt reopening and linked withdrawal. Supervised use remains gated. |
| C05 | test_inventory, test_integrity, test_branch_manager_transfer_and_count_review, store.cjs | PASS · synthetic manager transfer with both legs, branch reassignment, independent count approval, actor and reason, stale and concurrent review, archived product and variant receipt denial. Physical pilot remains gated. |
| C06 | test_insights_flow, test_store, test_finance_commerce, test_accounting, insights.0004 | PASS · local sale-day positions, cash refunds, supplier debt, recoverables, landed cost, provider returns after a statement match, recorded expenses, trial totals, reconciliation and closed period. Synthetic evidence only. |
| F06 / T07 | store.cjs, workspace.cjs and reports.cjs | FAIL · All nine panels opened by keyboard for an empty tenant. Tested delayed overview and account language switches, P01 branch retry and stale forecast, P02 retry, P03 delayed history, P04 retry and stale spend, P05 SKU selection, incoming orders, warehouse and draft retries, P06–07 interrupted and stale reads, P08 late reply and P09 stale search link removal. Report filters persist across workspace tabs. Review confirmation resets on exit and changing business clears the panels. Verify remaining panel and language combinations, including changes between inbound order pages, and the separate P09 source and handoff flow. |
| C07 / F04 / T04 / T05 | test_store, test_sales | PASS · local T04/T05 in store.cjs, two guests, last-unit race, privacy, status interruption, late payment, blocked handover, refund and journal reconciliation. Provider and physical operations remain gated. |
| P01 | test_sku_forecast.py, test_insights_flow.py, insights.0005 | BLOCKED · synthetic SKU selection and availability checks. Independent merchant comparisons, missing uploads and interval coverage remain outstanding. |
| P02 | test_insights.py, insights.0002 and buyer review | BLOCKED · synthetic precision, recall, prevalence and sparse groups. Merchant data lead to independently score the 60-day holdout by cohort. |
| P03 | test_insights.py and test_insights_flow.py | BLOCKED · tied ranks, sparse groups and net returns on synthetic fixtures. Merchant cohort stability, movement and uplift require independent evaluation. |
| P04 | insights.0009 and 0011, paged spend entries, receipt credits, attribution and budget suppression | BLOCKED · merchant finance to supply approved invoice matches and holdout. |
| P05 | insights.0006 and 0013, [incoming order review](runbooks/qualification.md#incoming-purchase-orders), test_insights, test_stock_audit, test_insights_flow and [weekly replay](runbooks/qualification.md#weekly-stock-replay) | BLOCKED · synthetic lead and weekly alerts, pending orders, expiry, immature histories, missed stockouts, paired historical decisions and excess days covered. Merchant operations must verify opening snapshots, actual first receipts, service levels and excess days against an approved independent holdout. |
| P06 | test_campaign_journeys_replay_late_gaps_and_automated_traffic and insights.0007 | BLOCKED · synthetic replay, late arrival, missing steps, four windows and declared crawlers covered. Verify real coverage, event loss and automation filtering against approved traffic. |
| P07 | insights.0010, test_review_audit, test_insights_flow | BLOCKED · language filtering, category-only evidence, immutable revisions, conflicting decisions, offline scorer and synthetic English and Kiswahili labels. Independent reviewers to score macro F1, negative recall and abstentions by language. |
| P08 | insights.0009 and 0011, requests, net costs, refunds, paged receipts and unattributed bucket | BLOCKED · merchant finance to reconcile fees, returns and attribution to approved channel statements. |
| P09 / F05 / T06 | test_store, test_insights_flow, store.cjs, insights.0008 | FAIL · native budget, scope, publication withdrawal and refresh tests. [Offline fit scorer](runbooks/qualification.md#p09-supervised-fit-evaluation) tested on synthetic records only. Guide withdrawal, reviewed answers and real human queue acceptance remain unverified. Proposed Shopify G0–G5 blocked on separate founder approval, merchant, source rights and frozen cases. |
| T08 | [Browser accessibility checks](runbooks/container.md#accessibility-evidence), workspace.cjs and store.cjs | FAIL · Local keyboard recovery for interrupted login and comparison, cashier and shopper quantity errors, removal and order status. Automated scans and doubled root text cover six states. Complete native zoom, screen reader, slow network, focus visibility and keyboard checks across remaining surfaces. |

The operational pilot still needs seven supervised trading days and cashier usability evidence. Keep the proposed fit pilot disabled. Neither sample size nor local test success authorizes a merchant-facing action. See [qualification criteria](runbooks/qualification.md).

## Technical and global checklist

The first column lists the technical checklist and every corresponding global checklist ID. The TRD IDs below are independent of the product and journey IDs above. Combined rows share a disposition and remediation.

| Controls | Status | Evidence or required action |
|---|---|---|
| A01, ENG-005, SEC-009 | FAIL | test_route_policy and test_access_matrix check contract verbs, public exceptions, anonymous denial, wrong actor for 205 operations, expired proof for 139 and all 62 organization GETs before membership and after manager revocation. All 310 active role and organization GET combinations matched the declared permissions on local fixtures. Finish role coverage for writes, scoped records and background tasks. |
| A02, ENG-107 | PASS | Argon2id first, unique salts, verified legacy upgrade, stale update rejection and reset in test_authentication. |
| A03, ENG-002, ENG-091, ENG-092 | FAIL | Concurrent auth limits and recovery throttling. Test progressive delay, lockout, fair tenant quotas and shared-IP recovery. |
| A04, ENG-029 | FAIL | Authenticator enrollment, replacement and recovery are implemented. Verify privileged action step-up, concurrent denial, delivery and key recovery before live use. |
| A05, ENG-093 | FAIL | Single-use reset, old session denial and UI request. Verify browser completion, expired replacement and production email delivery. |
| ENG-094 | N/A | No passwordless magic login endpoint in accounts/urls.py. Reopen on addition. |
| A06, ENG-095, ENG-096 | N/A | No passkey or federated identity routes or backend. Reassess before enabling. |
| A07, ENG-028, SEC-007, SEC-017 | FAIL | Rotation, logout, absolute and idle expiry tested. Local cross-tab logout and live admin demotion to cashier tested, including reassignment between branches with separate posted receipts. Verify all privilege changes and recovery in staging. |
| A08, ENG-099, ENG-100 | FAIL | No issued bearer/refresh API for staff. Rotate and invalidate provider credentials with the merchant before live use. |
| A09, A10, ENG-006, ENG-034, ENG-090, ENG-097, SEC-016 | FAIL | SQL grants, assigned staff, owner protection and denied day reads. Live demotion denies the prior invoice register and journal access. Complete export, worker and remaining role-change coverage. |
| A11, ENG-003, ENG-004, ENG-103, SEC-008 | BLOCKED | Platform owner to verify runtime secret store, historical credential rotation, image and log scan and old-key rejection. Explicit SameSite in base settings. |
| ENG-101, ENG-102 | PASS | Production settings use HttpOnly and Secure for session and CSRF. Confirm actual cookies behind staging proxy at B05. |
| B01, ENG-007, ENG-008, ENG-009, ENG-039, ENG-089, SEC-010, SEC-013 | FAIL | Strict commercial contracts, new auth and filter rejection, centralized errors. Finish all endpoint allowlists and localized safe error and retry responses. |
| B02, ENG-030, SEC-001 | FAIL | Bound SQL in day report and existing domain calls. Require full stored routine and export review. |
| B03, ENG-031, ENG-082, SEC-002 | FAIL | test_portal enforces CSP, text nodes for reports. Verify hostile output fixtures across all views. |
| B04, ENG-032, SEC-003, SEC-004 | FAIL | CSRF middleware, credentialed same-origin requests, no cross-origin middleware. Tested valid cookie and CSRF with approved and denied origins. Staging TLS and proxy checks remain. |
| B05, ENG-027, ENG-083, ENG-084, ENG-106 | BLOCKED | Platform operator to verify redirect, frames, TLS, HSTS rollout and verified DB TLS through trusted proxy. |
| B06, ENG-085, ENG-086 | FAIL | Fixed provider host, bounded response and no redirect following. Verify egress policy and outbound deadlines. |
| B07, ENG-088, SEC-005 | FAIL | Production debug off, literal routes, non-root image. Complete review of worker, command and template boundaries. |
| B08, ENG-040, SEC-014 | N/A | No file upload handler on exposed Commerce routes. Reassess before accepting uploads or media. |
| ENG-087 | PASS | Literal portal asset routes and denied non-asset path in test_portal. |
| B09, SEC-012 | BLOCKED | Platform owner to prove private backup storage and restricted restore access. No approved public bucket. |
| B10, ENG-041, SEC-011 | N/A | No inbound payment or Shopify webhook. Verify signed original bytes and replay before introducing either. |
| B11, ENG-033 | FAIL | Python and Playwright package audits returned no known findings. Review 188 Debian advisory matches, interpreter and other image layers before promotion. |
| C01, ENG-098 | FAIL | Nine actual PostgreSQL security suites and restore checks. Compare deployed role ownership, write policies and grants. |
| C02, ENG-036 | FAIL | Nested context and commit/rollback tested. Verify cancellation and reuse with actual deployment topology. No external pool configured. |
| C03, ENG-037 | FAIL | Exact numeric domain types, composite keys and sales integration. Finish full physical dictionary and drift checks. |
| C04, ENG-011, ENG-067 | FAIL | Capture plans, p95, write cost and query counts across representative tenant sizes. |
| C05, C06, ENG-020, ENG-035, ENG-070 | FAIL | Concurrent sales, transfers, refunds, partial checkout replay and final collection under duplicate and distinct keys. test_worker_expires_bound_reservation confirms a paid checkout waiting on worker locks via pg_blocking_pids, then refusal without a payment or withdrawal. test_concurrent_final_collection_posts_once reconciles AR, cash, sales and inventory. test_provider_verification_and_statement_matching synchronizes bank and mobile collection lookups, stale success after reversal and repeated refund commands. Verify sustained retries and approved provider behavior. No inbound callback. |
| C07, ENG-038 | FAIL | Archived stock guard and linked reversals. Verify every archive boundary and separate erasure controls. |
| C08, ENG-012 | BLOCKED | Clean migrations and reversal of report and portal functions locally. Database lead to supply approved upgrade snapshot and lock rehearsal. |
| C09, C10, ENG-013, ENG-074, ENG-105 | BLOCKED | Synthetic restore only. Recovery operator to demonstrate encrypted offsite restore, key separation, WAL replay, RPO ≤15 min and RTO ≤4 h. |
| C11, ENG-104 | FAIL | Immutable commands, events and journals. Review sensitive read, export, denial and privileged audit coverage. |
| D01, ENG-022 | BLOCKED | Platform owner to verify trusted hops, body limits, deadlines and TLS routing. |
| ENG-023 | N/A | Single same-origin monolith. Reconsider gateway at multi-service or partner policy boundary. |
| D02, D03, ENG-001, ENG-046, ENG-047 | BLOCKED | Platform owner to exercise node removal, multi-instance quotas and connection capacity. DB-backed sessions and outbox are local foundations. |
| D04, ENG-048, ENG-049, ENG-050 | FAIL | Liveness and schema-aware readiness. Run drain, lease release, termination and restart tests. |
| D05, D06, ENG-018, ENG-019, ENG-021 | FAIL | Connection and SQL deadlines, three attempts sharing a 15-second execution budget and provider outage simulation. Add end-to-end transport, commit and provider circuit recovery tests. |
| D07, D08, ENG-026, ENG-042, ENG-043 | FAIL | Commercial outbox, duplicate and dead-letter tests. Verify scheduling, catch-up limits, redrive alerts and restart. |
| ENG-071 | N/A | WSGI request path and synchronous commands. Reassess if ASGI or async consumers are deployed. |
| D09, ENG-014, ENG-044 | PASS | No shared application response cache. API no-store and public shell revalidation in middleware and portal routes. Reopen before caching business data. |
| D10, ENG-015, ENG-045 | N/A | Single primary and same-origin assets. Revisit if read saturation or geographic latency breaches G01/G02. |
| D11, ENG-065, ENG-072 | BLOCKED | Platform lead to run representative capacity and memory soak with approved budget and metrics. |
| E01, E02, E03, ENG-056, SEC-006, SEC-015 | FAIL | Read-only literal catalogue, refreshed price links, stock withdrawal, store publication and isolation, unknown instruction regression. Verify disable controls, handoffs and all tenant boundaries. |
| E04 | BLOCKED | Product lead to freeze independent merchant cohorts and drift decisions per product. |
| E05, E06, E07, E08, ENG-075 | BLOCKED | Privacy reviewer to document jurisdiction, data inventory, notices, retention and transfers, erasure through restore and consent handling for each market. |
| E09 | BLOCKED | Incident lead to rehearse isolation, notification, preservation and recovery. |
| E10 | BLOCKED | Merchant and accountant to validate KYC, reversal timing, fees, cutover, treatment and fiscal issuance. Current preview has no issuing authority. |
| F01, ENG-059, ENG-060, ENG-079 | BLOCKED | Release owner to verify branch protection, independent review and debt ownership before merging this branch. |
| F02, ENG-024, ENG-057, ENG-058 | BLOCKED | Pinned build inputs and local smoke. Platform lead to review staging IaC, image scan, private networking and drift. |
| F03, ENG-025 | FAIL | Local gates and workflow changes. Verify hosted run, immutable promotion, tenant rollback, feature expiry and disable paths. |
| F04, ENG-061, ENG-062, ENG-063 | FAIL | v1 additive paths, regenerated contract and byte comparison. Finalize detailed response contracts, release version, consumer compatibility and migration notes. |
| F05, ENG-010, ENG-064 | FAIL | Local unit, integration, SQL and browser evidence. Complete T01–T08 including restricted roles. |
| F06, ENG-076, ENG-077 | FAIL | Partial automated WCAG coverage in English and Kiswahili with reduced motion and enlarged text at 320 CSS pixels. Complete WCAG 2.2 AA assessment with assistive technology, touch devices and human translation review. |
| F07, ENG-068, ENG-069 | FAIL | Business-local date filters and UTF-8 bilingual tests. Add midnight, DST, combining marks and cutoffs. |
| F08, ENG-016, ENG-052, ENG-053, ENG-054 | FAIL | Structured request IDs and redacted exception logging. Verify distributed spans, sink access, retention and error aggregation. |
| F09, ENG-017, ENG-051, ENG-055 | BLOCKED | Operations owner to configure probes, alerts, escalation and recovery notifications in staging. |
| F10, ENG-066, ENG-080, ENG-081 | PASS | Reproduced receipt mismatch and Firefox CSRF denial, read exceptions and [Django CSRF documentation](https://docs.djangoproject.com/en/5.2/ref/csrf/), added regressions and retested. |
| F11, ENG-108 | BLOCKED | Argon2 in use. Release owner to obtain scoped independent assessment, remediation and retest before rollout. |
| G01, G02, G03, ENG-078 | BLOCKED | Platform and product leads to run frozen capacity budgets, field vitals and assistant latency and cost study. Browser script transfer is measured separately. |
| G04, ENG-073 | BLOCKED | Owner to set spend cap, alerts and uptime evidence. |
| G05 | BLOCKED | Release lead to obtain four-hour soak, independent restore, exact build digest, reviewer, UTC decision and approved tenant cohort. |

## Interaction assessment

| Controls | Status | Evidence or required action |
|---|---|---|
| UX-001, UX-017 | PASS | CSS provides 90 ms button feedback only without reduced motion. Disclosure, focus and status updates are immediate. |
| UX-002 | PASS | Static placeholders after 300 ms, retry and stale response tests in reports.cjs with reduced motion. |
| UX-003 | N/A | Text-only lot selector has no product thumbnail. Revisit with approved catalogue media. |
| UX-004 | N/A | No appointments. Use a basket review action for checkout. |
| UX-005 | FAIL | Associate timely localized field feedback without implying a server save. |
| UX-006, UX-011, UX-012 | FAIL | Pressed navigation and heading focus exist. Verify keyboard order, history restoration and interruptible transitions across views. |
| UX-007 | N/A | No illustrative public statistics. Financial totals must remain stable. |
| UX-008, UX-013, UX-014, UX-015 | N/A | No public storytelling pages. Keep transactional content visible and independent of hover. Reassess for editorial media. |
| UX-009 | N/A | No staffed Shopify queue yet. Require acceptance evidence before any Sent indication. |
| UX-010 | N/A | No approved saved-item operation. Do not represent a state that cannot persist. |
| UX-016 | N/A | No published product media pipeline. Reassess with approved derivatives, captions and alternatives. |
