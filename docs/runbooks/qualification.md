# Intelligence qualification and rollout

The owner/admin overview uses one authorized organization, currency and local calendar at a time. The `local-2` qualification block counts evidence for each product. Its validation and automatic action flags remain false. Do not use a large count as approval to predict, change a price, spend money, contact customers or create orders.

## Reproduce

Use the disposable CI bootstrap, a matching local Chromium and ChromeDriver for browser coverage, and synthetic fixtures. Run from the backend directory.

```sh
python -m pytest -q tests/unit/test_insights.py tests/integration/test_insights_flow.py tests/integration/test_store.py tests/integration/test_workspace_browser.py
```

Require every selected integration test to execute. A skipped browser or integration test is missing evidence. Do not enable CI flags against a shared or recovered database. Test data are invented. They establish arithmetic and workflow behavior only.

## Independent evaluation

Use an approved, isolated, purpose-limited merchant data set. Record the business, consent basis, reporting timezone, data interval, missing uploads, return lag, model version, sample sizes and cutoffs in the merchant's restricted evaluation record. Keep raw data, user identifiers, provider references and review text out of Git. Separate training, calibration and final evaluation chronologically. Freeze policy thresholds before inspecting the final holdout. For every product record errors by cohort and the fallback outcome, and retain the underlying sample count. Do not pool tenants.

| Product | Local output and fallback | Evidence required for release |
| --- | --- | --- |
| 01 Forecast | Four same-weekday observations per daily estimate. Compare daily unit and revenue MAE with the previous weekday one week earlier over identical rolling folds. Short histories use the weekly baseline or abstain. | Check stockouts, holidays and missing uploads. Compare SKU and aggregate errors over independently complete weeks. Require an improvement over the baseline on intended use cases. Review coverage by season. |
| 02 Retention | Three distinct visits in 365 complete days allow an overdue index. At 1.5 times the mean interval review service. A 60-day holdout measures precision, recall and prevalence on up to 5,000 eligible historical customers. Sparse histories use inactivity flags. | Confirm a meaningful absence horizon, compare precision with prevalence and check intervention lift against a consenting control group. The index is not a probability. |
| 03 Segments | Mid-ranked recency, frequency and net spend among up to 500 displayed records, plus prior activity and suggested follow-up. Fewer than five buyers use descriptive groups. | Compare tied ranks and group movement to independently calculated cohorts. Check stability and incremental repeat purchases. Membership alone does not give marketing permission. |
| 04 Marketing | Explicit attribution, spend per order and ROI drive review suggestions. Fewer than ten orders or inconsistent counts suppress budget tests. | Reconcile spending with independently verified invoices, net returns and cost. Test incrementality using a held-out audience before changing budgets. |
| 05 Stock and pricing | First receipt per purchase order over one year informs lead days. The fallback is seven days. Thirty-day sales determine rate and one standard deviation over lead time provides a scenario buffer. Review weekly. ±5% scenarios hold unit cost fixed. | Measure actual lead times, stockout misses, days of excess stock and service level. Check pending purchases and a full sales window for each SKU. Test elasticity separately. |
| 06 Behavior | Consenting campaign visits link views to carts. Missing or out-of-order events are counted. No identity join to purchases. | Verify consent, duplicate suppression, event loss and order under interrupted networks. Exclude automated traffic. Avoid individual journey claims from aggregate conversions. |
| 07 Feedback | Bilingual keywords, abstention rate, topic and negative counts over two consecutive 30-day windows. Negation or conflicting polarity calls for manual review. | Independently label representative English, Swahili and mixed-language feedback. Measure macro F1, negative recall, topic accuracy and abstentions by language. Ten synthetic phrases are regression cases only. |
| 08 Channels | Contribution deducts known merchandise cost and campaign spend. Compare stage conversion rates for bottlenecks. Missing spend leaves contribution blank. | Reconcile revenue, refunds, orders and attributed margin with each channel source. Check missing acquisition links and fees before reporting net profit. |
| 09 Assistant | Re-query the current catalogue on follow-up. Compare available prices in like units among returned results. Staff can open filtered checkout. Guest comparison uses the displayed offers. No purchase from text. | Evaluate retrieval recall, grounded price and quantity accuracy, latency and handoff success by language. Require zero unauthorized writes or tenant leaks. Keep checkout confirmation independent. |

## Monitoring and rollback

Eight preceding weeks of daily absolute residuals enable a historical 90th-percentile error band. Each later evaluation week uses only earlier errors. Daily ranges are withheld when calendar gaps are present. Coverage is descriptive and has no guaranteed probability. Review when the latest 28-day mean absolute error exceeds twice the preceding 28 days. Recheck underlying uploads first. The model recalculates on refresh, with no external inference cost or persistent training job. Measure database time and resource consumption at pilot scale.

Monitor `insights.coverage` for products without evidence, omitted rows, gaps and inconsistent funnels. Review request timing and failures. Do not enable request-body logging. If evidence deteriorates, use the documented manual fallback and suspend business action. Compare the next version on a fresh unseen interval. Require responsible merchant review before adopting a new decision policy.

Deploy frontend and API together after additive migrations. For rollback stop new provider checks, resolve outstanding retail keys and preserve all status history. Keep the handover block in place and reconcile any returned funds before restoring service. Follow the [recovery procedure](backup-and-recovery.md) on an independent target.
