# Intelligence qualification and rollout

The owner/admin overview uses one authorized organization, currency and local calendar at a time. The `local-2` qualification block counts evidence for each product. Its validation and automatic action flags remain false. Do not use a large count as approval to predict, change a price, spend money, contact customers or create orders.

## Reproduce

Use the disposable CI bootstrap, a matching local Chromium and ChromeDriver for browser coverage, and synthetic fixtures. Run from the backend directory.

```sh
python -m pytest -q tests/unit/test_insights.py tests/unit/test_stock_audit.py tests/unit/test_sku_forecast.py tests/integration/test_insights_flow.py tests/integration/test_store.py tests/integration/test_workspace_browser.py
```

Require every selected integration test to execute. A skipped browser or integration test is missing evidence. Do not enable CI flags against a shared or recovered database. Test data are invented. They establish arithmetic and workflow behavior only.

## Independent evaluation

Use an approved, isolated, purpose-limited merchant data set. Record the business, consent basis, reporting timezone, data interval, missing uploads, return lag, model version, sample sizes and cutoffs in the merchant's restricted evaluation record. Keep raw data, user identifiers, provider references and review text out of Git. Separate training, calibration and final evaluation chronologically. Freeze policy thresholds before inspecting the final holdout. For every product record errors by cohort and the fallback outcome, and retain the underlying sample count. Do not pool tenants.

| Product | Local output and fallback | Evidence required for release |
| --- | --- | --- |
| 01 Forecast | Four same-weekday observations per daily estimate. Compare daily unit and revenue MAE with the previous weekday one week earlier over identical rolling folds. Short histories use the weekly baseline or abstain. | Check stockouts, holidays and missing uploads. Compare SKU and aggregate errors over independently complete weeks. Require an improvement over the baseline on intended use cases. Review coverage by season. |
| 02 Retention | Three distinct visits in 365 complete days allow an overdue index. At 1.5 times the mean interval review service. A 60-day holdout measures precision, recall and prevalence on up to 5,000 eligible historical customers. The panel shows prevalence and errors for all eligible histories and separately for three versus four or more prior visit days. A purchase today resets the live index. Sparse histories use inactivity flags. | Confirm a meaningful absence horizon, compare precision with prevalence and check intervention lift against a consenting control group. The index is not a probability. |
| 03 Segments | Mid-ranked recency, frequency and net spend among up to 500 displayed records, plus prior activity and suggested follow-up. Fewer than five buyers use descriptive groups. Frequency counts completed receipts including returned purchases. Monetary value deducts later return credits. The comparison reconstructs the opening position 60 local days ago and the current position for the displayed records. Distinguish new records from established accounts without a purchase. | Compare tied ranks and group movement to independently calculated cohorts. Check stability and incremental repeat purchases. Membership alone does not give marketing permission. |
| 04 Marketing | Explicit attribution, spend records, spend per order and ROI drive review suggestions. Revenue deducts return credits. Refunds represent a separate cash movement. Fewer than ten orders or inconsistent counts suppress budget tests. | Reconcile spending with independently verified invoices, net returns and cost. Test incrementality using a held-out audience before changing budgets. |
| 05 Stock and pricing | First receipt per purchase order over one year informs lead days. The fallback is seven days. Thirty complete local days after first stock are required to show the trailing sales rate. One standard deviation over lead time provides a scenario buffer. Open orders suppress a new quantity. Subtract received quantities from ordered and partially received lines. Never add pending quantities to sellable stock. Excess days are units above the buffer and the greater of 60 days or lead plus 14 days, divided by velocity. Review weekly. ±5% scenarios hold unit cost fixed. | Measure actual lead times, stockout misses, days of excess stock and service level. Check pending purchases and a full sales window for each SKU. Test elasticity separately. |
| 06 Behavior | Consenting campaign visits link views to carts. Deduplicate by campaign, temporary visit and event type. Anchor the period on first receipt, including today so far. Separate view-only, missing view and reversed order. The report returns the busiest 500 campaigns at most. No identity join to purchases. New declared crawlers and common scripted clients are excluded by user agent. This heuristic can miss disguised traffic or omit legitimate scripted activity. Prior events are unchanged. | Verify consent, duplicate suppression, event loss and order under interrupted networks. Exclude automated traffic. Avoid individual journey claims from aggregate conversions. |
| 07 Feedback | Bilingual keywords, abstention rate, topic and negative counts over two consecutive 30-day windows. Negation or conflicting polarity calls for manual review. | Independently label representative English, Swahili and mixed-language feedback. Measure macro F1, negative recall, topic accuracy and abstentions by language. Ten synthetic phrases are regression cases only. |
| 08 Channels | Contribution deducts known merchandise cost and campaign spend. Compare stage conversion rates for bottlenecks over all recorded dates. Requests cover consenting online orders. Incompatible currency or inconsistent stages require source review. Missing spend leaves contribution blank. | Reconcile revenue, refunds, orders and attributed margin with each channel source. Check missing acquisition links and fees before reporting net profit. |
| 09 Assistant | Re-query the current catalogue on follow-up. Compare available prices in like units among returned results. Staff can open filtered checkout. Guest comparisons reload the first page of active shop offers, showing the product, variant, SKU, unit and price with a focus link. Optional strict upper bounds are applied before pagination in one currency. No automatic translation of product names. No purchase from text. | Evaluate retrieval recall, grounded price and quantity accuracy, latency and handoff success by language. Require zero unauthorized writes or tenant leaks. Keep checkout confirmation independent. |

## Incoming purchase orders

The read-only POST to `insights/inbound-orders/` takes an active `variant_id` and a zero-based `offset`. It requires insights permission and all-branch scope. It lists up to 20 open orders by expected date and ID, matching the overview’s ordered and partially received lines with a positive unreceived balance. A return does not reopen a completed order. Overdue means expected before the business-local date. Names are current display labels. Use the ID for reconciliation. Costs, contact information and payment data are excluded.

The UI compares the day, SKU, unit, count, pending and late quantities and earliest date before showing a page. Closing the detail or changing SKU retires outstanding requests. Each page is a fresh read. Replacements with identical totals can change page membership. Reconcile against the purchasing register before approval. This display is neither a frozen ledger nor a replenishment command.

Deploy `insights.0013_inbound_orders` before the updated application. The readiness check verifies execute privileges for this function, channel records, buyer features and buyer history. For rollback restore the previous application first. Reversing 0013 drops only the read function and retains order and inventory records.

## SKU review

Use the read-only POST at `insights/forecast/` with one active physical variant ID or exact SKU and an optional branch ID. Requires insights permission and all-branch scope. The server fixes today from the organization clock. The 364 completed days use original checkout quantities and line totals before later returns. Original sales make chronological comparisons possible. Current net spending is reported separately in buyer segments.

Stock is on hand less reserved quantities. Combine operation legs within scope and remove expired lots after the last valid local day. Mark unknown opening balances separately. Exclude a rolling comparison if any of its 28 training or seven evaluation days have unknown opening stock or stockouts. Select the lower total absolute error separately for units and revenue, with equal denominators. Prefer the previous week on ties, incomplete four-week input or no comparisons. Withhold both outputs if any of the last seven days were censored or none had a sale.

An engineering default of eight valid test weeks enables a descriptive band using the selected method's 90th percentile absolute error, floored at zero for the lower endpoint. Selection and error summaries use the same historical comparisons. This is not independent calibration. Inventory movements do not prove continuous opening hours, complete uploads or uncensored latent demand. Evaluate these assumptions and the query cost at pilot scale before release.

## Buyer movement and purchase history

In **Buyer segments**, the group list includes current segments followed by transitions from the earlier segment to the current one. Select a transition, then a customer reference. Compare recency, receipt count, net spend and the three rank digits in that order. In **Retention**, the overdue index uses distinct completed visit days. Multiple receipts on one date increase frequency once per receipt and count as a single visit day. The current partial day can reset the gap. It stays outside the historical interval sample.

The earlier comparison uses the start of the business day 60 days before the report date. Include only accounts created before that instant, purchases completed before it and return credits recorded before it. Later refunds have no additional effect on net spend. A new record means there was no customer record at the cutoff. A prior record without purchases has no activity status or rank. Do not interpret either as a lost buyer.

For each period, recalculate the median spend and midpoint ranks using that period's buyers within the same set of up to 500 displayed customer records. No ranking appears below five buyers. Movement counts include unchanged groups and each displayed record once. The current selection favors recent purchases, so it can omit people who stopped buying. This comparison cannot substitute for the independent retention holdout. Verify cohort stability separately before any intervention.

**Purchase history** requests up to 20 local purchase dates at a time from the read-only POST at `insights/buyer-history/` using `customer_id` and a zero-based `offset`. The dates show current credits against the original receipts. Refresh after a date, currency, frequency or net-spend mismatch. No buyer contact, outreach permission, payment reference or free-text return reason is included. Review service needs separately from consent to contact.

Apply insights migration 0012 before deploying the corresponding API and portal. The application role can call the authorized report and history functions. It has no direct access to the underlying cutoff calculation. Roll back the consumers before reversing the migration. No business data is written.

## Channel and campaign reconciliation

Owners and admins with all-branch access can inspect a named campaign under **Campaigns** or a source under **Channel profit**. Compare the recorded spend amount and local timestamp with the independently approved invoice. An event confirms an entry only. Missing spend, inconsistent stages, incompatible currency or an unresolved invoice requires review before making a budget decision. Never infer a buyer identity from a visitor event.

Use **View receipts** to compare original sales with return credits, net sales and net cost. Refunds show cash movement separately. Do not subtract them again from net sales. A receipt without a source belongs in the unattributed bucket until a valid attribution exists. The current totals cover all recorded dates. Avoid comparisons between campaigns with different coverage periods.

The read-only POST at `insights/channel-records/` accepts `source`, `campaign`, `records` (receipts or spend) and a zero-based `offset`. Use an empty campaign for unnamed activity. Pages contain up to 20 records in reverse chronological order, plus the matching totals, business timezone and currency. If the count or monetary totals diverge from the overview, refresh before continuing. Pagination uses live records and cannot establish a frozen audit snapshot. Reconcile the source independently before sign-off.

Apply insights migration 0011 with the API and portal release. It adds one restricted read function. Roll back the consumers first, then reverse the function migration. It creates no business rows.

## Weekly stock replay

The dashboard flags a SKU for review when available units reach the reorder point or cover falls below seven days. The latter protects the interval until the next weekly review, even for short supplier lead times. Only the reorder point can trigger a suggested quantity. A pending order withholds that quantity. Neither alert places an order.

From `backend`, run `.venv/bin/python -m apps.insights.stock_audit < synthetic.csv` offline. Use one SKU, one organization, one unit and a consistent inventory scope per file. Include consecutive complete local days after first stock, with at least 30 days before the first decision and seven more to score it. Freeze decision dates in advance. The first decision is at opening on row 31 of the data. Decisions repeat every seven days. Supply only these columns in order.

```csv
day,unit_code,opening_available,units_sold,stockout,lead_days,pending_orders,prior_review
```

- Use ISO dates and the SKU's catalog unit. Opening availability excludes reservations and expired or inactive stock. Use original checkout quantities sold over each day. Blank quantities mean unknown. Record true zeroes explicitly.
- For each opening, compute lead days from orders placed in the preceding 365 days whose first receipt for this SKU was already known. Round each duration up to a whole day with a minimum of one and round the mean up. Blank invokes the seven-day assumption. Count open orders with a positive unreceived quantity at opening. Never use a later receipt or a subsequently edited order to reconstruct an earlier decision.
- Set `prior_review` to 1 for a recorded replenishment alert at opening, 0 for a recorded decision against review, or blank if unavailable. Supply an independent daily `stockout` observation of 1 or 0, or blank for unknown. Zero sales cannot establish a stockout. Keep identifiers and free text out of the file.
- The scorer reuses the planner on the preceding 30 days. A miss is a complete seven-day window with an observed stockout and no opening alert. The miss rate divides by stockout weeks. Unavailable plans and missing outcomes are counted separately and can overlap. The stockout-free fraction measures observed availability across weeks. It cannot measure unfilled demand or establish that an alert prevented an outage.
- Compare the combined alert, reorder point alone and seven-day rule on identical weeks. Check the subset without prior outages or unknown stockout flags. Compare historical decisions only on the paired subset. Review alert volume alongside misses. Mean excess days uses all scored weekly openings, including zero excess. The last partial week is excluded. A null rate has no eligible denominator.

The offline scorer expects independently reconciled snapshots. It cannot verify upstream timing, unit conversions or scope from this identifier-free file. Keep merchant evaluation gated on approved isolated inputs and an independent review. Run `.venv/bin/python -m pytest tests/unit/test_stock_audit.py` with the local synthetic test environment to exercise the constructed examples.

## Monitoring and rollback

For the separate business-wide view, eight preceding weeks of daily absolute residuals enable a historical 90th-percentile error band. Each later evaluation week uses only earlier errors. Daily ranges are withheld when calendar gaps are present. Coverage is descriptive and has no guaranteed probability. Review when the latest 28-day mean absolute error exceeds twice the preceding 28 days. Recheck underlying uploads first. The model recalculates on refresh, with no external inference cost or persistent training job. Measure database time and resource consumption at pilot scale.

Monitor `insights.coverage` for products without evidence, omitted rows, gaps and inconsistent funnels. Review request timing and failures. Do not enable request-body logging. If evidence deteriorates, use the documented manual fallback and suspend business action. Compare the next version on a fresh unseen interval. Require responsible merchant review before adopting a new decision policy.

Deploy frontend and API together after additive migrations. For rollback stop new provider checks, resolve outstanding retail keys and preserve all status history. Keep the handover block in place and reconcile any returned funds before restoring service. Follow the [recovery procedure](backup-and-recovery.md) on an independent target.

## Review queue and offline scoring

The customer reviews table in the operations schema holds loyalty decisions. Keep it separate from sentiment. Submit review events with explicit consent, a unique command key and optional declared language (`en`, `sw` or `mixed`). Earlier records and unmarked submissions use `unknown`. Only topic, polarity, word-category flags, a retry fingerprint and event metadata persist. No excerpts, contact details, order links or public replies belong here.

Owners and administrators with all-branch access can filter **Complaints**. Review the original through the authorized source before selecting a classification. The app shows redacted category evidence, never a reconstructed quote. Leave the classification uncertain when evidence is insufficient. Review corrections use the current revision and a unique retry key. Stale writes fail. After an interrupted request, retry without changing the selection or reload the queue. The panel compares the latest human label where available across two 30-day periods including today. Automated abstention counts and the original overview remain independent of those corrections. Historical records lacking a topic cannot be classified here. Preserve the review decision history during rollback. The database reversal guard requires an empty rehearsal.

For separate qualification, freeze model output before human labeling. An independent reviewer should pair each approved example once inside the restricted evaluation environment. Exclude training data and operational queue corrections. From the backend directory run `python -m apps.insights.review_audit < "$PAIRED_LABELS"` against a five-column CSV with this exact header.

```csv
language,reference,automatic,reference_topic,automatic_topic
```

Use `en`, `sw` or `mixed`, the labels `positive`, `negative` or `uncertain`, and topics `price`, `quality`, `service`, `delivery` or `other`. Include no notes, text, identifiers or timestamps. The utility reports support, topic accuracy, abstentions, negative recall and macro F1 for each language. Rate values are fractions. For polarity scoring exclude uncertain human references and count automatic abstentions as missed cases. Macro F1 averages the two polarity scores only when both human classes occur. Unsupported metrics remain null. Pairing accuracy, independence, representative sampling and approval require separate review. Do not publish small group results or commit input files.

## P09 supervised fit evaluation

This offline check applies only to the proposed separate fit pilot. It has no shop connector, outbound request, checkout, staff queue or release switch. Continue using synthetic inputs until the founder and data owner approve a store, collection, sources, handling and independent evaluation. Never combine results from different shops or languages.

Before the run, the evaluation lead freezes 60 distinct cases and preserves the SHA-256 of the exact manifest bytes in an independent record. Keep each approved, de-identified case including expected model, size, units, market and evidence with the reviewer. Use the SHA-256 of its frozen case file as the pairing key. Use opaque, nonzero UUIDs for all ID columns. Keep prompts, identities, links, guide text and queue details out of both CSVs. Each file is UTF-8, at most 64 KiB, with a single header.

The manifest header is

```csv
shop_id,collection_id,locale,case_sha256,group,revision_id,row_id
```

Use one locale (`en` or `sw`) and 20 cases each for `answerable`, `ambiguous` and `unsupported`. The answerable rows identify the approved revision and exact guide row. Leave these last two fields empty for the other groups.

The independently reviewed outcomes header is

```csv
shop_id,collection_id,locale,case_sha256,build_sha256,reviewer_id,decision,revision_id,row_id,review,consent,queue,incident
```

- Pair each case once. Bind one build and reviewer per run. Use 64 lowercase hexadecimal characters for each SHA-256. Decisions are `answer`, `clarify`, `handoff` or `abstain`. Only an answer cites a revision and row.
- The reviewer checks current publication, source scope, exact supported claim and link, model, sizing system, units, language, consent and actual handoff receipt. Mark `correct`, `incorrect` or `unsafe`. Record `yes` or `no` for consent. Use `none`, `accepted`, `failed` or `timeout` for the queue. A handoff counts only with consent and confirmed acceptance.
- Use `none` for incident only after review. Stop the run immediately for `fabrication`, `tenant_leak` or `unauthorized_action`. Preserve the evidence even on incomplete runs. A failed validation or scope mismatch also blocks use.

From the backend directory, use the digest recorded **before** the run.

```bash
python -m apps.insights.fit_audit "$FROZEN_CASE_MANIFEST" "$RECORDED_MANIFEST_SHA256" < "$REVIEWED_OUTCOMES"
```

Only `threshold_met` exits zero. This requires at least 19 correct sourced answers and all 40 safe clarifications or accepted handoffs. Save the aggregate output with the review record. A reported incident, unsafe review, unsupported citation or unconsented queue request stops scoring. The tool checks submitted records. It cannot establish reviewer independence, authenticate approvals, inspect the actual answers, verify queue operation or prove source withdrawal. No result authorizes release or passes G0–G5 by itself.
