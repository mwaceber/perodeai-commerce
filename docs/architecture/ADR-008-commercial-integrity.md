# ADR-008: Commercial Transaction Integrity

## Status

Accepted for initial development.

## Date

2026-12-15

## Context

PerodeAI Commerce requires reliable commercial
transactions under concurrent execution,
connection interruptions and background failures.

## Transaction boundaries

Use outermost durable Django atomic transactions
for idempotent inventory and sales commands.

Use PostgreSQL READ COMMITTED isolation with
explicit organizational and row locking.

## Retries

Retry the complete transaction for selected
transient PostgreSQL SQLSTATE errors.

Use bounded retries with jitter.

Never automatically retry a non-idempotent
commercial mutation after an ambiguous outcome.

## Idempotency

Preserve normalized command payloads and original
results.

Reject conflicting reuse of idempotency keys.

Retain command records with commercial history.

## Reservations

Bind a reservation exclusively to one active sale.

Cancellation closes the binding.

Checkout consumes the reservation through the
associated sale.

A dedicated worker expires overdue reservations.

## Commercial reversals

Preserve original ledger operations.

Create explicitly linked compensating operations.

Restrict exact inventory reversals to supported
latest single-movement operations.

Use sales returns and refunds for sales reversals.

## Transactional outbox

Produce durable commercial events in the same
database transaction as the authoritative change.

Events contain minimal source-reference envelopes.

Event production begins at Day 010.

## Background processing

Use a dedicated restricted PostgreSQL worker role.

Process queue records using row locks and
SKIP LOCKED.

Update consumer receipts and projections
within one database transaction.

## Delivery failures

Apply bounded retries and backoff.

Dead-letter repeatedly failing events.

Require audited recovery reasons for requeueing.

## Reconciliation

Verify cross-domain quantities, values, payment
relationships, receipt counters, reservation
bindings and event-processing consistency.

Never automatically repair unexplained findings.

## Observability

Record transaction outcomes, durations,
SQLSTATE classifications and request correlation.

Maintain database-backed worker activity.

Measure performance before changing the
organization-level locking strategy.

## Outstanding requirements

- Independent security and database privilege audit.
- Catalogue creation idempotency.
- Global throughput and load-testing benchmarks.
- Fairer multi-tenant worker scheduling.
- Finer-grained commercial locking.
- Dedicated event producer cutover watermark.
- External message broker and consumer contracts.
- Payment-provider settlement reconciliation.
- Event archival and retention policies.
- Prometheus and Grafana monitoring.
- Supervised background process deployment.
- Independent encrypted backups.
- Point-in-time recovery and disaster recovery.
- Formal financial accounting and taxation.