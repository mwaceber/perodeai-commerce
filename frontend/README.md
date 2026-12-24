# Team workspace

The same-origin entry point is `/`. Django serves the workspace assets from
`backend/apps/portal/public/`. This avoids a second service, third-party scripts
and a separate JavaScript build. Production still requires HTTPS at the proxy.
The shell contains no business data. It uses the existing session, obtains a
CSRF token for writes and clears old figures before changing businesses.
Requests from a previous view cannot repopulate the next view.

The login page includes activation for invited employees. An invited first-time owner can review the business name, country, base currency, local time zone and first branch before submitting. Tanzania is the default. The country is part of the registration record. A country selection does not enable local tax rules or payment processing. Owners and admins see today's
sales and gross profit, the past seven complete local days, stock, customer
activity, campaign performance, feedback, the trial balance and bilingual
catalogue lookup. Missing information is shown separately from zero. Monetary
strings retain their original precision. The dashboard reports recorded sales,
not independent payment verification.

## Sales counter

Staff and managers enter the sales counter for the selected business. Only active warehouses in assigned branches are offered. If none appear, ask the owner to review membership and warehouse status. Managers also have **Manage stock** for assigned warehouses. Owner and admin reports remain separate.

1. Choose **New sale**, confirm the warehouse, find a product by name or SKU, check the lot and price, then add the quantity. Remove a line before changing its quantity.
2. Use a walk-in sale for full payment or find an existing customer by exact reference or full name. Check the selected customer before confirming credit. The search covers this business and returns only matching names, IDs and references.
3. For split tender enter the amount for each method. Include a distinct verified reference for each electronic payment of the same method. For a part payment or unpaid invoice, select a named customer and review the remaining balance. Verify any funds separately before recording them.
4. Open **My receipts** to see the original prices, withdrawals, return credit, net payments, outstanding and refundable amounts for your own sales. The receipt shows recorded amounts. Check settlement with an authorized operator. Refer returns, refunds and later collections to the owner or admin.
5. If the response is interrupted, sign in again in the same browser, reopen the business and choose **Check previous request**. A successful check opens the recorded receipt or seals a missing request before retry. If the warehouse or permission has changed, contact the owner to reconcile the request. Never submit a replacement sale while the first is unresolved.

The server rechecks access on every request and replay. The pending slot stores an opaque command key scoped to the account and business. Closing the browser can clear this slot if storage is temporary. A tab clears its workspace at the server's last reported expiry. Browsers that support BroadcastChannel clear sibling tabs on account changes. Revocation by a separate operator is enforced on subsequent requests. The browser has no real-time push channel for remote revocations.

## Design decisions

The market-stall mark links an everyday shop to the rising bars of a sales
chart. Deep green carries primary actions and net sales. A lime panel highlights
the one recommendation to consider. Coral is confined to the illustration.
A pale green-grey background separates white tables from the canvas. These
choices keep figures readable on a phone without relying on color alone.

| Text and background | Contrast ratio |
| --- | --- |
| Ink #142D28 over paper #F4F7F5 | 13.56 to 1 |
| Pine #154F42 over lime #CBFF68 | 8.09 to 1 |
| Muted #526761 over white | 6.05 to 1 |
| White over pine #154F42 | 9.42 to 1 |

Use system fonts, tabular numerals, explicit labels, visible keyboard focus,
native controls, horizontally scrollable tables and reduced-motion settings.
Only the active report is displayed. Figures stay in memory and no password,
transaction or customer record is stored in browser storage. Onboarding reuses
the same command key for unchanged retries within the current page session.
There is no offline write queue.

## Verification

Run `node --check backend/apps/portal/public/app.js`. On an isolated test
database configured with the repository CI flags, set TEST_CHROME and
TEST_CHROMEDRIVER to matching local binaries. Run
`python -m pytest -q tests/integration/test_workspace_browser.py` from backend.
The test starts a loopback WSGI server, creates synthetic businesses, checks a
desktop and a 375-pixel viewport, switches tenants and signs out. Never use
the development or recovered database for this test.

## Retail operations

In an owner or admin session, choose the correct business before opening a form.

1. **Add product** creates a physical product, its first active variant and price, an inventory item and default lot together. Use a distinct SKU. Advanced lot setup remains in the inventory API.
2. **Add warehouse** connects a location to an active branch. Use an existing warehouse if available.
3. **Receive stock** records a direct receipt with exact quantity, unit cost and source. For a purchase order use **Receive order**. Neither workflow creates a supplier invoice.
4. **Receive order** finds placed and partially received orders by supplier, warehouse or order ID. Confirm the warehouse, choose an eligible lot per delivered line and enter only what arrived. Leave skipped quantities blank. Use a separate receipt with a distinct delivery reference for another lot on the same line. Add any landed expenses and mark the ones charged by this supplier. Procurement checks the outstanding quantities and uses the agreed order costs.
5. **New sale** takes one or more lots from one warehouse. Filter by SKU or name and choose **Add to sale** for each line. Narrow the filter if there are more than 100 matching lots. Leave **Walk-in customer** selected or search by name or reference and explicitly select a customer. **Find** keeps the current selection. Customer and open-order searches return 25 matches at a time.
6. Verify the funds independently. For a single payment choose the method. To divide the total, choose **Split payment** and enter each amount. Add up to 20 payments, with a distinct reference per electronic payment of the same method. Check the allocation and confirm receipt. Price changes, unavailable stock, duplicate references and mismatched totals stop the whole sale. The workspace records funds already received and never initiates a transfer.

For API clients use POST `retail/lookup/` with `resource` set to `customers` or `orders`, optional `search` and zero-based `offset`. For outstanding lines send `resource` set to `lines` with `purchase_order_id`. POST `retail/supplier-receipts/` accepts the procurement goods receipt payload. POST `retail/checkout/` accepts a `payments` array of method, decimal amount and optional external reference. The legacy single payment fields are mutually exclusive with the array. Preserve payment order when retrying.

### Review and reconcile supplier bills

Open **Supplier bills** as owner or admin. Search by supplier, delivery reference, order ID or invoice. Filter by invoice status or overdue date. The three totals cover all matching deliveries, including later pages. Keep expected invoices, unpaid balances and supplier recoverables separate.

1. Select a delivery and expand **Delivery breakdown**. Compare the delivered quantities, costs and charges to the paper or electronic invoice. Enter its reference, issue date and exact amount. Only expenses billed by this supplier count. The current procurement policy matches one invoice to one receipt. Investigate mismatches before recording anything.
2. Reopen the invoice to check the due date, status, payments and credit references. Compare the amount on the supplier statement **for this invoice** with the recorded balance. Enter a negative number if the supplier owes you. This optional comparison stays in memory and makes no posting.
3. Record only a verified outgoing cash, mobile money, bank or card payment. Electronic payments require the external reference. Include a cash voucher reference when available. Partial payments are allowed. The form never sends money.
4. Record a verified credit note against its existing purchase return. The available amount is limited by the return and invoice. Physical returns currently use the procurement API. A credit after payment may create a recoverable. Track repayment separately and consult the accountant before any adjustment.
5. Confirm the document and record it once. The result shows the balance **at posting**. Find the delivery again for the latest position. If another operator changed it, review the entries again before resubmitting.

POST `retail/payables/` with optional `search`, `bucket` and `offset` for 25 results per page, or `receipt_id` alone for detail. The writes at `retail/supplier-invoices/`, `retail/supplier-payments/` and `retail/supplier-credits/` use the procurement document fields with `confirmed` set to true. Payments and credits require `expected_paid` and `expected_credited` from the selected review. Keep these values unchanged when replaying. Validate the panel using `node --check backend/apps/portal/public/payables.js`.

### If a connection drops

Use **Check previous request** on the same browser, account and business.
The server either returns the original result or blocks that key from posting
later. If nothing was saved, review the original payment evidence and enter
the operation again. Never charge a customer again to recover a missing response.
If browser storage was cleared or you are on a different device, reconcile
receipts, stock movements and tender records before submitting anything new.

The only retail recovery value in local storage is an opaque command UUID
under an account- and business-specific key. It is removed after the outcome
and refreshed dashboard are available. No form payload is queued. Browsers
supporting Web Locks reject simultaneous submissions from another tab.
Direct clients must keep the original Idempotency-Key and repeat unchanged
validated data. POST resolve/ with an empty JSON object and the same header
only when you are prepared to close an undelivered request.

Also check `node --check backend/apps/portal/public/retail.js`. The opt-in
browser regression recovers a partial order receipt, creates a location and
product, receives stock, searches for a customer, and recovers a split cash and
mobile money sale after a simulated lost response and browser reload.

## Commercial operations

The owner/admin workspace exposes six additional panels. Select the business first, then an activity. Review the selected record before confirming. The write controls share the recovery mechanism above. If the server rejects a stale review, reopen the activity and check the latest records. Never repeat a physical movement or send money to resolve a browser timeout.

| Panel | How to use it |
| --- | --- |
| Purchasing | Add a supplier with terms and lead time. To pause new orders, turn off purchasing. Create a draft by selecting a supplier and warehouse, then add each product and cost. Review the lines before approving. Submit to the supplier separately and mark placed. Use **Receive order** for deliveries. Return goods by delivery and lot. Post the corresponding credit note under **Supplier bills** when received. |
| Customers | Add or edit a customer and a unique external reference. Check completed purchases, net sales, last visit and amount due. Record voluntary membership only with consent. Clear membership to withdraw. The program tracks visits and membership without issuing points, discounts or marketing authorization. |
| Team & branches | Create or edit locations, invite employees, cancel pending invitations, inspect permissions, assign roles and select permitted branches. Revocation removes assignments. Admins cannot appoint other admins. Ownership transfer remains separate. Invitations go to the configured email service after commit. If delivery fails, check the pending invitation, cancel it and invite again. New employees select **Activate invited account** with their activation token, then sign in and choose **Join business** with the separate membership token. Confirm the business, role and branch scope before accepting. Existing accounts skip activation. Tokens are single use. If the response is lost, sign in again to check the account before retrying. The management workspace is limited to owners and admins. |
| Manage stock | Select a warehouse and lot. A physical count includes reserved quantity. Review the variance before posting. Additional units require a cost. Shortages use inventory valuation. Count history includes unchanged counts. Adjustments and transfers require a reason. |
| Customer invoices | For an unpaid sale select a named customer and choose **Invoice a named customer for later payment** in **New sale**. This completes the sale and deducts stock immediately. Find the invoice to print it, collect verified partial or full payments, record returns and restock only sellable goods. Record a refund against the original payment after funds have been returned. Receivable and refund totals cover every matching invoice. |
| Financial reports | Select a date range to view income, period debits and credits, cash and settlement movements or the balance sheet at the end of the period. Inspect posted journal lines separately. Balance sheet equity includes cumulative earnings. Cash movements include card clearing. The reports cover posted entries from the opt-in accounting cutover. Check opening balances and provider statements independently. |

Customer invoices use the existing sales receipt number. The printable view uses current customer details. It is a commercial record with no fiscal certification. Payment and refund actions record operator-confirmed funds. They never initiate a transfer. Printing uses the browser's print dialog.

The API adds POST `retail/register/` for authorized reads and POST `retail/operations/{action}/` for writes. See `backend/openapi.yaml` for the allowed actions and fields. Supply a UUID Idempotency-Key and `confirmed: true`. Keep the original normalized payload, including any timestamps, revisions, amounts and order-line sequence for retries. Session, CSRF and actor binding apply. Run `node --check backend/apps/portal/public/operations.js` alongside the other script checks.

## Trading day and recovery

Owners and admins with all-branch access can open **Gross profit today → Show calculation**. Select the sale date and branch, then choose **Review**. A receipt expands to show its stock movements. The selected business time zone governs day boundaries.

| Section | How to interpret the figures |
| --- | --- |
| Sales by trading day | Sales completed on that date, updated for subsequent payments, returns and refunds. Gross profit deducts merchandise cost. |
| Payments and refunds | Cash, electronic tender and refunds recorded on that date regardless of sale date. Provider confirmation counts current positive evidence for online orders. Check cash, cards and offline bank collections separately. Up to 20 store payment exceptions link back to their receipt numbers. |
| Online store statements | Merchant statement matches by settlement date. Fees and net amounts are from those entries. A later reversal keeps the original match and flags a return. Reconcile the return against a separate statement. |
| Current balances | Current unpaid invoices and refundable or recoverable amounts across dates. Check unbilled deliveries before relying on supplier debt. Supplier recoverables and debts remain separate. |
| Delivery costs | Landed costs on goods received that day increase inventory value. Avoid deducting them again as daily expenses. |
| Organization ledger | Select all branches for cumulative journal debits and credits through the selected posting date, expenses excluding merchandise cost for the day, and the latest period cutoff. Reconciliation exceptions cover all recorded commercial activity since accounting cutover. Manual journal entries can apply to the whole business. |

The panel is read-only. Reviewing a date never closes an accounting period. Investigate exceptions before drawing conclusions. A matched statement row is evidence from an imported record, and requires independent verification against the provider.

At checkout use **Record part payment** for a named customer. Enter each
confirmed tender, check the remaining debt and confirm once. The API checks
prices and total and commits the receipt and tenders together. Use the existing
pending-request recovery before trying a new sale. The unpaid invoice and
fully paid workflows retain their original contracts.

**Forgot password?** uses an email token. The response is generic. Never put
a token in a link, log, public ticket or storage. Old sessions require login
after rollout. Staff sessions expire after 30 minutes of inactivity with
minute-level activity updates and a fixed 12-hour maximum.

## Reviewing stock changes

In **Manage stock**, choose **Movement history**. Search by SKU, warehouse code or name, lot, reason, operation or movement ID. Selecting either leg of a transfer shows the withdrawal and receipt together. Each line shows the quantity change, reservation change, unit and balance version. An operator ID identifies the actor. **Count history** links an adjustment to its movements and recorded reason. A count with no variance has no stock movement. Movement history is limited to owners and admins with inventory audit authority.

### Edit an active product

As owner or admin, open **Manage stock → Edit product and price**. Search by product, variant or SKU. Review the unit and currency. Changing the product name affects all variants. A price or acquisition cost applies to the selected SKU immediately, including published offers. Clearing the cost records an unknown cost. Earlier sales and stock valuation remain unchanged. After a conflict, reopen the item and review all fields again. After a lost response, use **Check previous request** before retrying. Staff and managers cannot view private cost records or submit this edit.

### Counts and transfers

1. As manager, select **Manage stock → Transfer between warehouses**. Select the source, lot and a different destination, then enter the quantity and a reason. **My counts and transfers** shows the two movement IDs and signed quantities. Both branches must still be assigned to recover the result.
2. For a count, include reserved units. Enter the physical quantity and the reason, then confirm **Submit physical count**. This records a proposal. Stock remains unchanged pending review.
3. A different owner or admin selects **Review manager counts**, checks the warehouse, lot, operator, reason and variance, and approves or rejects with a reason. Enter cost only for additional units. Approval applies a normal stocktake with inventory and ledger checks. Reject outdated counts and request another physical count, even if intervening transfers restored the same quantity.
4. If a response is lost, use **Check previous request**. Review the final decision and any movement IDs in the original record. Never record a second adjustment to clear an outstanding proposal.

### Propose and activate a new product

1. As manager, choose **Manage stock → Propose product**, select an assigned branch, and enter the product name, size or variant, SKU, unit, price and acquisition cost. Supply the existing supplier and warehouse codes or select creation and enter names. A new supplier needs lead time and payment terms in days. An existing supplier must be active and enabled for purchasing. Existing warehouses must be active in the selected branch.
2. Confirm and submit. **My product requests** shows the proposed details and decision for current assignments. Acquisition costs are omitted after submission. This step does not make an offer public or receive inventory.
3. As owner, open **Manage stock → Review new products**. Review the branch, manager, SKU, cost, price, supplier, terms and warehouse. Approval activates the product for the organization, sets its preferred supplier and creates its default lot with no stock. Eligible stocked items can appear in an already published store. The approval does not place a purchase order.
4. If a code or SKU conflicts, check the existing record. A failed approval leaves the request pending and rolls back the whole operation. Reject it with an explanation before submitting a corrected proposal. Reassignment or revocation blocks approval. Use **Check previous request** after a lost response.

### Manager deliveries and duplicate items

- Choose **Receive order** to see placed and partially received orders for active warehouses in assigned branches. Check the branch, warehouse, supplier and order before selecting lots. Enter only accepted quantities. Record any landed expenses, confirm the details and submit. Changing a line or expense clears confirmation. An interrupted request can be checked after reloading using **Check previous request**. If the assignment changed, have the owner reconcile the original delivery before posting again.
- For an existing SKU, owners and admins can expand **View existing product** after a conflicting product submission. The owner can also inspect an exact match while reviewing a new request. Check the product and variant status before proceeding. An archived SKU remains in use.

### Returning to Insights

Within one report, switching workspace tabs preserves the open panels, filters and details. Leaving Insights clears the feedback approval checkbox. Review the source again before confirming a correction. Refreshing the overview, changing business or signing out clears those panels and filters.

### SKU forecast review

In Insights open **Weekly seasonality**. Choose a listed product or type its exact SKU, then choose a branch or all branches and one to seven days from today. If the branch list fails to load, only the combined scope is available. Select **Retry branches** and verify the branch before reviewing a single location. Select **Review forecast**. Inspect earlier weeks in the business timezone. Compare each daily estimate with last week and the four-week weekday mean. A dash means the comparison lacks evidence. Unknown opening stock, stockouts or no recorded sales last week can suppress the forecast. Check upload completeness, outstanding orders and current availability before acting. This view cannot place orders.

### Buyer review

In **Retention**, choose an available group and a customer reference. Check days since purchase, distinct visit days, average interval and activity change. A score of 75 warrants service review. Use the 60-day test to compare precision with prevalence. A dash means the value cannot be calculated. In **Buyer segments**, check recency, receipt count and net spend after returns. The panels use short references and cannot contact buyers. Verify consent independently before any marketing.

### Purchasing and prices

Choose **Purchasing and prices** in Insights and select a SKU.

1. Compare sellable quantities with inbound and overdue units. **Review incoming orders** shows each open order across branches, earliest expected first. Match the order ID, supplier, destination, receipt quantity and remaining units before making another commitment. If the totals change, refresh the overview.
2. **Review lots** lists physical and reserved quantities for the selected warehouse. An expired lot can still be physically present. A failed balance check means the quantities are unknown. **Retry lot review** repeats that warehouse and page. Check missing uploads and stockouts before relying on the sales rate.
3. **Open purchase draft** filters products by the SKU. **Retry purchasing** retains that filter after an opening failure. Select the supplier and destination explicitly. If a search fails, press **Find** to repeat it. Running a new supplier search clears that supplier’s unsaved form.
4. Verify the exact product, quantity, unit cost and delivery date. Select **Add line**, inspect the total and confirm separately to save. Removing a line clears confirmation. Opening or closing the form sends no order.

### Campaign visits

In **Shopper journeys**, choose 7, 30, 90 or 365 local dates through today. Select **Review visits** and a campaign. Basket conversion here counts baskets recorded at or after the view divided by recorded views. Check view-only visits, missing views and events in reverse order separately. A reload can start a new visit. Counts cannot identify a buyer or explain why someone left.

### Campaign and channel review

Choose **Campaigns** or **Channel profit** in Insights and select a source. The review uses all recorded dates in the business currency. Review requests only cover consenting online orders. A missing request count means that stage is unavailable. Compare original sales less credits with net sales, then check actual refunds separately. Match the number, total and latest date of recorded marketing expenses to invoices. Check fees separately. Missing spend suppresses contribution, and zero spend suppresses ROI. No budget changes are made.

### Catalogue follow-ups

Search for a name, SKU or price limit such as `Fragrance under TZS 30,000` or `Manukato chini ya TZS 30,000`. A limit is exclusive and uses the shop currency. Product words are matched literally. Select **Compare prices** or type `cheapest` or `nafuu` to refresh prices. The comparison covers the first 24 refreshed matches and groups them by unit. If the connection fails, choose **Retry search** to repeat the failed request. The search field regains keyboard focus when the retry succeeds. Follow a link to focus a product. Adding it and requesting an order require separate actions. For fit, dimensions or missing specifications, check with the shop.

### Feedback labels

Under **Complaints**, choose the submitted language and topic, then **Review signals**. Negative and uncertain events appear with pending items first. Check the original through your authorized feedback source. This tool retains only categories, no message excerpts. Without adequate evidence, keep the result uncertain. Confirm the label to save a new revision. Reload before resolving a conflict. A review neither changes consent nor sends a reply. Original automated counts are kept alongside the corrected 30-day comparison.
