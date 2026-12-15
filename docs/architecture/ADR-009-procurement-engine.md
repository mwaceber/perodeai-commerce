# ADR-009: Procurement and Supplier Management

## Status

Accepted for initial development.

## Date

2026-12-15

## Context

PerodeAI Commerce requires traceable supplier
purchasing, merchandise receiving, acquisition
costs and supplier settlement.

## Decision

Establish a dedicated commerce_procurement schema.

Reuse catalogue supplier identities and the
existing inventory ledger infrastructure.

## Supplier management

Maintain supplier purchasing profiles and
append-only historical quotations.

Preserve purchasing terms in purchase orders.

## Purchase orders

Use tenant- and branch-owned purchase orders.

Preserve agreed variants, quantities and costs.

Support draft, approved, ordered, partially
received, received, cancelled and closed-short
states.

Purchase order creation does not increase stock.

## Goods receipts

Post actual merchandise deliveries against
approved and placed purchase orders.

Prevent receiving quantities above original
purchasing commitments.

Commit goods receipt records and inventory
movements within the same database transaction.

## Landed costs

Allocate attributable acquisition expenses
proportionally by received merchandise value.

Use deterministic cumulative rounding.

Post exact extended inventory acquisition value.

Distinguish supplier-charged expenses from
independent third-party acquisition expenses.

## Supplier invoices

Initially match one invoice to one goods receipt.

Require invoice value to match received merchandise
and supplier-charged acquisition expenses.

Record unmatched receipts separately.

## Supplier settlement

Support partial and complete supplier payments.

Prevent payments exceeding outstanding liability.

Payments record confirmed outgoing tenders;
they do not initiate or verify external transfers.

## Purchase returns

Reference original goods receipt lines.

Withdraw merchandise at actual inventory valuation.

Prevent returns exceeding received quantities
or physical stock availability.

## Supplier credits

Record confirmed supplier credits separately
from physical purchase returns.

Cap credits against the supported original
merchandise entitlement.

Expose overpaid supplier positions separately.

## Security

Use existing organizational authorization,
branch restrictions and controlled functions.

Separate approval, receiving, invoice,
payment and purchasing cost authority.

Prevent direct runtime table access.

## Transaction integrity

Reuse Day 010's transaction executor.

Require idempotency keys for procurement mutations.

Retain original commercial records and command
history.

Emit procurement events through the existing
transactional outbox.

Extend global commercial reconciliation.

## Outstanding requirements

- Purchase order amendments and versioning.
- Mandatory separation of purchasing duties.
- Multi-currency and exchange rates.
- Multi-warehouse procurement.
- Multiple lots per order line in one receipt.
- Supplier communication integrations.
- Advance supplier payments and deposits.
- Consolidated and partial supplier invoices.
- Invoice discrepancy approval workflows.
- Late-arriving landed expenses.
- Third-party carrier liabilities.
- Supplier payment reversals and reimbursements.
- Cross-invoice supplier credit allocation.
- Formal accounts payable accounting journals.
- Goods-received-not-invoiced accounting.
- Organization-local commercial dates.
- Typed reporting response contracts.
- Expanded procurement regression testing.