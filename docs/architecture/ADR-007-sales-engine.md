# ADR-007: Sales and Commercial Transaction Engine

## Status

Accepted for initial development.

## Date

2026-12-14

## Context

PerodeAI Commerce requires an authoritative
commercial transaction engine integrating its
catalogue, inventory, tenancy and identity domains.

## Decision

Implement organization- and branch-owned sales
through controlled PostgreSQL transaction functions
and authenticated Django domain services.

## Transaction lifecycle

Supported stored states are draft, confirmed,
completed and cancelled.

Refunded is derived from complete merchandise
returns and complete reversal of collected payments.

Completed and cancelled records are immutable
through supported interfaces.

Draft modification requires cancellation and
replacement.

## Customer association

Maintain an initial customer registry in
commerce_crm.

Walk-in sales may have no customer association.

Future CRM capabilities extend these identities.

## Historical pricing

Sale lines preserve product identity, descriptive
snapshots, catalogue price revision and unit price.

Confirmed quotations retain their agreed price.

## Discounts

Support line-level and transaction-level
discounts.

Allocate transaction discounts proportionally
using deterministic cumulative rounding.

Discount authority is separately restricted.

## Inventory integration

Reuse the existing inventory posting and
withdrawal valuation primitives.

Checkout withdraws physical merchandise or
consumes a matching inventory reservation.

A sale and all its inventory changes commit
atomically.

## Cost of goods sold

Record actual inventory withdrawal valuation.

Do not derive historical COGS from current
catalogue acquisition costs.

## Payments

Record cash, mobile money, bank and card tenders.

Support mixed and partial payments.

Payments must not exceed outstanding balances.

Electronic references are unique within the
organization and payment method.

Payment records do not independently verify
external provider settlement.

## Returns

Returns reference original sale lines.

Return credits and original acquisition costs
are allocated proportionally.

The final return absorbs rounding residuals.

Restockable merchandise restores inventory value.

Non-restockable merchandise retains its cost.

## Refunds

Refunds reference original payments.

Refunds cannot exceed the available commercial
refund balance or the original refundable tender.

Historical payment records remain immutable.

## Receipt numbering

Use an organization-specific transactional counter.

Receipt allocation rolls back with failed checkout.

References are internal commercial identifiers,
not certified fiscal receipts.

## Currency

Use exact decimal settlement amounts and
configured currency precision.

Preserve the original sale currency.

## Security

Reuse organizational RBAC, account-generation
verification and branch access restrictions.

Separate sales, discount, return, refund and
financial reporting authority.

Ordinary runtime roles cannot directly modify
commercial tables or access financial views.

## Idempotency

Every sales command requires a UUID idempotency key.

Keys are scoped to the organization and actor.

Identical retries return the original result.

Conflicting retries are rejected.

## Concurrency

Retain organization-level serialization.

Lock sales, stock balances and reservations
during commercial posting.

Failed checkout rolls back inventory, receipt
allocation, COGS and initial payments together.

## Outstanding requirements

- Editable shopping carts and order management.
- Quotation expiration.
- Service product sales.
- Multi-warehouse fulfillment.
- Exclusive reservation-to-order binding.
- Customer credit limits.
- Formal accounts receivable.
- Payment provider integrations and webhooks.
- Payment settlement and cash drawer reconciliation.
- Returns inspection and quarantine.
- Approval workflows.
- Tax calculation and fiscal receipt integration.
- Financial accounting journals.
- Automated cross-domain integrity monitoring.
- Fine-grained locking and throughput testing.
- Production security review.