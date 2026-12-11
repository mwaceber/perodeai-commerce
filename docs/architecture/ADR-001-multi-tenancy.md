# ADR-001: Multi-Tenant Organizational Architecture

## Status

Accepted

## Date

2026-12-09

## Context

PerodeAI Commerce must serve multiple independent
businesses using shared application infrastructure.

Each business requires isolated operational data,
organizational memberships, branch-level access,
commercial intelligence and AI capabilities.

The architecture must accommodate small businesses
and multi-branch organizations without requiring
customer-specific application deployments.

## Decision

Use a shared PostgreSQL database with:

- Domain-oriented schemas.
- Organization-scoped business records.
- UUID identifiers.
- Tenant-aware composite foreign keys.
- PostgreSQL Row-Level Security.
- Transaction-local tenant context.
- Organization-specific role-based access control.
- Explicit branch assignments.
- Restricted database runtime privileges.
- Separate tenant provisioning authority.

## Identity model

Identity principals are global.

Organizational authority is established through
memberships rather than global user roles.

Authentication credentials and session management
will be implemented separately.

## Tenant boundary

The organization is the primary tenant boundary.

Branches are subordinate operational boundaries
within an organization.

## Database security

Application runtime credentials must not possess
database ownership or schema modification privileges.

Tenant provisioning uses explicitly authorized
SECURITY DEFINER functions.

All privileged functions must use restricted search
paths and explicitly qualified application objects.

## Trust boundary

Tenant context is established by trusted backend code
after authentication and authorization.

Custom PostgreSQL settings are not independently
authenticated identity credentials.

RLS does not eliminate the requirement for SQL
injection prevention, authentication security,
credential isolation and backend authorization.

## Transaction contract

Every tenant-scoped operation must:

1. Begin a database transaction.
2. Establish verified principal and organization context.
3. Perform authorized database operations.
4. Commit or roll back.

Tenant context must not be persisted across requests.

A failed context establishment must abort the request.

## Data integrity

Tenant-owned relationships must preserve
organization-level referential integrity.

Foreign keys must include organization identifiers
where necessary to prevent cross-tenant associations.

## Migration ownership

Infrastructure and security policies are managed
through version-controlled SQL migrations.

The existing SQL-managed tables must not be
recreated by Django's ORM migrations.

## Alternatives considered

- Dedicated database per tenant.
- Dedicated schema per tenant.
- Application-only tenant filtering.

## Consequences

Benefits:

- Shared infrastructure efficiency.
- Consistent schema evolution.
- Centralized authorization.
- Database-enforced tenant isolation.
- Support for multi-organization identities.
- Support for multi-branch businesses.

Trade-offs:

- Shared database failure domain.
- Greater authorization complexity.
- Additional RLS performance considerations.
- Strong dependency on trusted application context.
- Requirement for tenant-aware indexing and testing.

## Future considerations

- Dedicated databases for enterprise customers.
- Tenant-aware caching and background jobs.
- Tenant-aware object storage.
- Connection pooling.
- Audit logging.
- Tenant data export and deletion.
- Subscription lifecycle.
- Tenant-specific backup and recovery.
- Custom organizational roles.
- Tenant-aware AI retrieval and model isolation.
