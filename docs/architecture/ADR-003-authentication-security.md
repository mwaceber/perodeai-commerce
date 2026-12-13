# ADR-003: Authentication and Identity Security

## Status

Accepted for initial development

## Date

2026-12-11

## Context

PerodeAI Commerce must authenticate human identities
before granting access to organizational operations.

Authentication must preserve the existing principal,
membership, RBAC and PostgreSQL RLS architecture.

## Decision

Use Django authentication with:

- The existing shared-primary-key user model.
- Argon2id password hashing.
- PostgreSQL-backed server-side sessions.
- Session generation-based revocation.
- Explicit CSRF enforcement.
- Same-origin browser authentication.
- Transaction-local tenant context.

## Account lifecycle

Initial registration is invitation-based.

Accounts are inactive until an email activation
token is consumed successfully.

Credential activation, password reset and account
status changes use controlled database functions.

## Token security

Activation and password recovery tokens contain
256 bits of random entropy.

Only SHA-256 token digests are stored in PostgreSQL.

Tokens are purpose-specific, expiring and single-use.

Credential operations serialize concurrent updates
through account row locking and state comparisons.

## Session lifecycle

Sessions expire after an absolute 12-hour lifetime.

Passwords, password resets and account status changes
invalidate previously issued session credentials.

Logout removes the current server-side session.

Production cookies require HTTPS and use host-only,
HttpOnly and SameSite protections.

## Database authority

The application runtime cannot directly query or
modify authentication credential tables.

Specific authentication operations are exposed
through explicitly authorized database functions.

Account invitations and account status administration
require the separate tenant operator environment.

Migration and administrator credentials must not
be loaded into the ordinary HTTP process.

## Tenant resolution

The authenticated principal UUID originates from
request.user and never from customer-supplied
identity parameters.

Organization identifiers are supplied by the
customer and independently authorized.

Tenant transactions and PostgreSQL RLS remain
responsible for organization-level data isolation.

## Rate limiting

Atomic PostgreSQL counters provide initial
multi-process rate limiting.

Limits apply to client IP addresses and account
identifiers where appropriate.

The fixed-window approach does not replace
edge-level abuse and denial-of-service protection.

## Security events

Authentication lifecycle changes record database
security events.

Ordinary application roles cannot directly update
or delete these event records.

The event store is not yet an independently
tamper-resistant audit system.

## Trust boundaries

The authentication runtime can retrieve specific
encoded credential hashes and invoke credential
lifecycle functions.

A fully compromised runtime is outside the current
application authentication trust boundary.

The shared runtime database role also controls
Django session records.

Future extraction of identity infrastructure may
reduce these trust boundaries.

## Outstanding deployment requirements

- Verified SMTP provider and sender configuration.
- Durable asynchronous email delivery.
- Account-enumeration timing mitigation.
- Trusted reverse-proxy configuration.
- Edge-level request and resource rate limiting.
- MFA and privileged operator authentication.
- Passkeys and enterprise SSO where required.
- Password hashing parameter upgrades.
- Credential and session incident-response procedures.
- Session device inventory and explicit logout-all.
- Pending invitation cancellation.
- Identity recovery and email-change procedures.
- Centralized audit monitoring and retention.
- Backup and disaster recovery verification.
- Independent application security review.

## Consequences

Authentication accounts remain independent of
organization memberships.

Businesses retain isolated authority and data.

The architecture provides an operational
authentication foundation without replacing the
existing tenancy system.
