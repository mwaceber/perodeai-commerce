# Commercial Integrity Recovery Runbook

## Purpose

Protect the authoritative commercial records
during operational incidents.

## Network interruption

Retry the original command using the same
idempotency key and unchanged validated payload.

Do not create a replacement sale merely because
the original response was not received.

## Failed checkout

Verify the sale remains confirmed.

Inspect the corresponding inventory movements,
payment entries and receipt allocation.

A failed atomic checkout must have no partial
commercial effects.

## Inventory discrepancy

Run the integrity report.

Inspect the original movement and current balance.

Use a linked reversal only when its restrictions
are satisfied.

Otherwise, escalate to a reviewed adjustment or
accounting correction procedure.

Never rewrite historical stock movements.

## Payment discrepancy

Inspect the original sale, payment reference,
return credit and refund history.

Internal payment records must be compared with
external evidence where applicable.

Do not mark external settlements as verified
without independent confirmation.

## Dead-letter event

Inspect its event ID, source record, failure
SQLSTATE and worker logs.

Resolve the consumer problem before requeueing.

Record an explicit recovery reason.

Verify that the event receives one consumer receipt
and the projection remains reconciled.

## Worker unavailable

Inspect the process, database connection and
worker activity records.

Restart using the restricted worker identity.

Verify backlog and overdue reservations decrease.

## Recovery verification

Run all database security regression suites.

Run commercial reconciliation.

Reproduce the original failure using an
independent regression test.

## Prohibited actions

- Deleting historical sales to correct balances.
- Rewriting immutable stock movements.
- Disabling integrity triggers as routine recovery.
- Faking failed migrations.
- Exposing administrative database credentials.
- Automatically repairing unexplained discrepancies.
### Execution budget

Commercial command execution shares a 15-second monotonic budget across up to three database attempts, including jitter between retryable errors. Each attempt sets a transaction-local statement timeout using remaining whole milliseconds. An exhausted budget never becomes a zero (unlimited) statement timeout. The lock timeout remains two seconds. The limit governs starting and timing statements. It does not guarantee an end-to-end HTTP deadline, database connection time, network delivery or commit acknowledgment. On a timeout or uncertain result, look up the original command and reuse its unchanged key and payload. Do not infer that an interrupted transaction failed to commit.
