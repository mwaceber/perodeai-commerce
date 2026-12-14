# ADR-006: Inventory Management Engine

## Status

Accepted for initial development.

## Date

2026-12-14

## Context

PerodeAI Commerce requires reliable physical
inventory tracking, stock allocation, valuation
and historical movement records.

Inventory integrity is fundamental to sales,
procurement, financial reporting and intelligence.

## Decision

Implement an append-only inventory movement
ledger and a transactional balance projection.

## Inventory identity

Every inventory item references one physical
catalogue variant.

Service products are excluded from inventory.

Stock balances are maintained by organization,
warehouse and inventory lot.

## Warehouse architecture

Warehouses belong to organizational branches.

Warehouse-specific operations require both
organizational permissions and branch access.

Stock-bearing warehouses and branches cannot
be deactivated through supported interfaces.

## Quantity integrity

On-hand and reserved quantities are nonnegative.

Reserved quantity cannot exceed on-hand stock.

Available quantity is calculated from the two.

Sale eligibility additionally depends on the
catalogue lifecycle, warehouse state and lot expiry.

## Valuation

Use moving weighted-average valuation at the
warehouse-and-lot level.

Receipts use actual supplied unit acquisition costs.

Catalogue reference acquisition costs are not
authoritative inventory valuation.

Withdrawals use proportional inventory value.

The final withdrawal removes rounding residuals.

## Stock ledger

All physical quantity, reservation and valuation
changes generate immutable movement records.

Movement and balance updates occur atomically.

Corrections use compensating movements rather
than rewriting historical entries.

## Transfers

Immediate internal transfers generate two
movements within a single database transaction.

Transferred quantity and valuation are conserved.

In-transit stock is deferred.

## Reservations

Reservations reduce available quantity without
immediately reducing physical stock.

Reservations can be consumed, released or expired.

Reservation consumption is prohibited after expiry.

Automatic scheduled expiry processing is deferred.

## Idempotency

Inventory commands require principal-scoped,
organization-scoped UUID idempotency keys.

Identical retries return the original result.

Conflicting retries are rejected.

## Concurrency

Retain organization-level serialization.

Use balance row locks for stock calculations.

Reject insufficient available stock rather than
allowing negative quantities.

Future throughput improvements require finer
locking and dedicated concurrency benchmarks.

## Security

Ordinary application roles have no direct
inventory table access.

Controlled functions enforce authentication,
organizational authority and branch permissions.

Valuation access is separately restricted.

## Reconciliation

Ledger quantities, reservation quantities and
inventory values are compared against the
transactional balance projection.

Discrepancies require investigation.

## Intelligence readiness

Inventory history supports replenishment,
stockout prediction, expiry risk and stock analysis.

Customer demand remains authoritative in the
future sales domain.

## Outstanding requirements

- Automated expiration workers.
- Partial and multi-lot reservations.
- FEFO lot selection.
- Stocktake sessions and approvals.
- Product packaging and unit conversions.
- Lot quarantine and quality management.
- Supplier invoice and receipt references.
- Procurement orders.
- Landed acquisition costs.
- Accounting-standard valuation review.
- Multi-currency procurement.
- Inventory impairment.
- In-transit transfer lifecycle.
- Fine-grained database locking.
- Automated large-scale reconciliation.
- Production load and security testing.