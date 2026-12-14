# ADR-005: Product Catalogue Architecture

## Status

Accepted for initial development.

## Date

2026-12-13

## Context

PerodeAI Commerce requires an industry-independent
product catalogue supporting transactional commerce,
inventory management, procurement, analytics,
machine learning and AI shopping assistants.

## Decision

Use a relational PostgreSQL catalogue within the
existing commerce_catalog schema.

Maintain separate parent product and sellable
product variant entities.

Every sellable product must have at least one
active, priced variant.

## Tenant isolation

All private catalogue entities are organization-scoped.

Tenant-aware composite foreign keys prevent
cross-organization catalogue relationships.

Protected catalogue tables use forced RLS.

Ordinary runtime roles have no direct catalogue
table access.

Controlled database functions independently
authorize the actor, organization and operation.

## Organizational permissions

Catalogue reading is available to active members.

Catalogue mutation, pricing, procurement and
private cost access require explicit permissions.

The existing organizational RBAC system remains
authoritative.

## Product identifiers

UUIDs are permanent relational identifiers.

SKUs are unique within an organization.

Barcodes and alternative identifiers are stored
as text to preserve their original representation.

## Product attributes

Typed attribute definitions support different
business industries without schema duplication.

Attribute values are constrained JSONB scalars.

Database triggers validate attribute types,
choices and product or variant scope.

## Measurement units

Global reference units define physical dimensions
and conversion factors.

The sellable unit is distinct from descriptive
physical characteristics such as bottle volume.

## Pricing

Monetary amounts use exact NUMERIC values.

Pricing changes append immutable revisions.

The highest revision represents the current price.

Expected revisions and database locks prevent
conflicting price updates.

Reference acquisition cost is not actual
inventory valuation or realized cost of goods sold.

## Product lifecycle

Supported states are draft, active, inactive
and archived.

Archived products are retained for historical
referential integrity.

Product and variant versions provide optimistic
concurrency control.

## Suppliers

Variants may have multiple suppliers.

At most one supplier may be designated preferred.

Procurement transactions are implemented separately.

## Product media

PostgreSQL stores media metadata rather than
binary image content.

Storage keys are generated from organization
and media identifiers.

Media remains pending until a future authorized
upload verification workflow succeeds.

## Auditing

Catalogue mutations generate database audit events.

Pricing revisions preserve monetary history.

Ordinary runtime roles cannot directly modify
catalogue audit records.

## Intelligence readiness

Structured product attributes support future
recommendations and semantic retrieval.

Historical prices support point-in-time analysis.

Stock availability and customer preferences
remain separate domain responsibilities.

## Outstanding requirements

- Product creation idempotency.
- Individual product retrieval and richer filtering.
- Category reparenting and recursive cycle prevention.
- Category-specific required attribute rules.
- Unique combinations of variant attribute values.
- Product attribute definition lifecycle management.
- Product and attribute historical snapshots.
- Product-specific packaging conversions.
- Barcode standard verification.
- Bulk import and export.
- Supplier relationship removal and fuller lifecycle.
- Currency-specific monetary settlement precision.
- Tax-inclusive and tax-exclusive pricing policies.
- Price lists and promotional pricing.
- Verified object storage upload workflows.
- Full-text and similarity-based product search.
- Finer-grained authorization and database locking.
- Public storefront catalogue projections.
- Independent production security and load testing.
