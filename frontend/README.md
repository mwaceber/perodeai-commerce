# Owner workspace

The same-origin entry point is `/`. Django serves the workspace assets from
`backend/apps/portal/public/`. This avoids a second service, third-party scripts
and a separate JavaScript build. Production still requires HTTPS at the proxy.
The shell contains no business data. It uses the existing session, obtains a
CSRF token for writes and clears old figures before changing businesses.
Requests from a previous view cannot repopulate the next view.

The login page includes activation for invited employees. A first-time owner can create a
Tanzanian retail business and its first branch. Owners and admins see today's
sales and gross profit, the past seven complete local days, stock, customer
activity, campaign performance, feedback, the trial balance and bilingual
catalogue lookup. Missing information is shown separately from zero. Monetary
strings retain their original precision. The dashboard reports recorded sales,
not independent payment verification.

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
| Team & branches | Create or edit locations, invite employees, cancel pending invitations, inspect permissions, assign roles and select permitted branches. Revocation removes assignments. Admins cannot appoint other admins. Ownership transfer remains separate. Invitations go to the configured email service after commit. If delivery fails, check the pending invitation, cancel it and invite again. New employees select **Activate invited account** with their activation token, then sign in and choose **Join business** with the separate membership token. Existing accounts skip activation. Tokens are single use. If the response is lost, sign in again to check the account before retrying. The management workspace is limited to owners and admins. |
| Manage stock | Select a warehouse and lot. A physical count includes reserved quantity. Review the variance before posting. Additional units require a cost. Shortages use inventory valuation. Count history includes unchanged counts. Adjustments and transfers require a reason. |
| Customer invoices | For an unpaid sale select a named customer and choose **Invoice a named customer for later payment** in **New sale**. This completes the sale and deducts stock immediately. Find the invoice to print it, collect verified partial or full payments, record returns and restock only sellable goods. Record a refund against the original payment after funds have been returned. Receivable and refund totals cover every matching invoice. |
| Financial reports | Select a date range to view income, period debits and credits, cash and settlement movements or the balance sheet at the end of the period. Inspect posted journal lines separately. Balance sheet equity includes cumulative earnings. Cash movements include card clearing. The reports cover posted entries from the opt-in accounting cutover. Check opening balances and provider statements independently. |

Customer invoices use the existing sales receipt number. The printable view uses current customer details. It is a commercial record with no fiscal certification. Payment and refund actions record operator-confirmed funds. They never initiate a transfer. Printing uses the browser's print dialog.

The API adds POST `retail/register/` for authorized reads and POST `retail/operations/{action}/` for writes. See `backend/openapi.yaml` for the allowed actions and fields. Supply a UUID Idempotency-Key and `confirmed: true`. Keep the original normalized payload, including any timestamps, revisions, amounts and order-line sequence for retries. Session, CSRF and actor binding apply. Run `node --check backend/apps/portal/public/operations.js` alongside the other script checks.
