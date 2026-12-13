# ADR-004: Business Onboarding and Organizational Management

## Status

Accepted for initial development.

## Date

2026-12-13

## Context

PerodeAI Commerce requires authenticated customers
to establish and administer independent businesses
without receiving platform-level database privileges.

## Decision

Implement customer onboarding and organizational
administration through Django domain services and
explicitly authorized PostgreSQL functions.

Reuse the existing identity principal registry,
authentication accounts, organizational memberships,
branch assignments, RBAC and RLS infrastructure.

## Business registration

Authenticated customers can register organizations.

The authenticated principal becomes the initial
primary organizational owner.

Organization creation, owner membership, initial
branch, settings and audit records are atomic.

## Idempotency

Business registration requires a UUID idempotency key.

Keys are scoped to the authenticated principal.

A repeated request with the same payload returns
the original organization.

A reused key with a different payload is rejected.

The onboarding ledger and organization creation
participate in the same database transaction.

## Organization settings

Organization-specific preferences are stored in
tenancy.organization_settings.

Currency and timezone remain authoritative in the
existing organization entity.

## Employee invitations

Employee invitations use random, expiring,
single-use tokens bound to an email address.

Only token digests are stored.

An authenticated recipient must possess the
corresponding verified email address.

New employees receive independent account
activation and organizational invitation tokens.

Existing account credentials are never modified
by an employee invitation.

## Membership management

Organizational owners may administer non-owner roles.

Administrators may manage managers, staff and
analysts but cannot appoint other administrators.

Ordinary membership administration cannot revoke
primary ownership or modify the actor's own role.

Role and branch assignment changes are atomic.

Membership revocation affects one organization,
not the global authentication account.

## Ownership integrity

A partial unique index enforces at most one
primary owner per organization.

Supported onboarding and transfer functions
maintain exactly one active primary owner.

Ownership transfer requires an existing eligible
administrator, owner confirmation, recipient
acceptance and password reauthentication.

The previous owner becomes an administrator.

## Branch management

Existing PostgreSQL RLS policies remain authoritative.

Branches are deactivated rather than deleted.

Branch identifiers and organization ownership
remain immutable to ordinary runtime operations.

## Concurrency

Sensitive customer administration operations
serialize through organization row locks.

Credential status is revalidated within the
new administrative database functions.

Database conflicts and retryable contention
are mapped to controlled API responses.

## Auditability

Database triggers capture organizational changes.

Audit events contain organizational identifiers,
actor context, request correlation and selected
non-secret change metadata.

Ordinary runtime and operator roles cannot
directly modify the new audit table.

## Security boundaries

The ordinary application does not possess
operator, migrator or administrator credentials.

Customer operations receive authenticated
principal identifiers from request.user.

Database context and credential lookup continue
to trust the application process.

This architecture does not protect against every
form of complete application runtime compromise.

## Outstanding requirements

- Durable asynchronous email delivery.
- Public account self-registration controls.
- Account enumeration timing mitigation.
- MFA-based ownership transfer confirmation.
- Independent tamper-resistant audit storage.
- Privileged operator access monitoring.
- Invitation resend and recovery user interfaces.
- Complete organization profile editing.
- Account and organization offboarding.
- Subscription and billing lifecycle.
- Idempotency retention and cleanup policies.
- Large-scale concurrency and performance testing.
- Production deployment and security review.
