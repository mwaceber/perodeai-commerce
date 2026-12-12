# ADR-002: Production Backend Architecture

## Status

Accepted

## Date

2026-12-11

## Context

PerodeAI Commerce requires a maintainable backend
that preserves the PostgreSQL security and tenancy
architecture established in previous milestones.

The backend must support transactional commerce,
business intelligence, machine learning, AI agents
and future external integrations.

## Decision

Adopt a modular Django application using:

- Python 3.13.
- Django 5.2 LTS.
- Django REST Framework.
- Psycopg 3.
- uv dependency management.
- Version-controlled dependency lockfiles.
- PostgreSQL 16.
- Gunicorn.
- OpenAPI.
- Pytest and Ruff.
- GitHub Actions.

## Application modularity

Domain services coordinate business operations.

API views coordinate HTTP requests and responses.

Persistent models represent database entities.

Business transaction boundaries belong to domain
services rather than arbitrary API views.

## Database authority separation

The HTTP application connects as perodeai_app.

Django migrations connect as perodeai_migrator
and explicitly assume perodeai_owner.

Tenant provisioning remains restricted to the
separate perodeai_tenant_operator role.

Privileged credentials must not be available to
ordinary HTTP request handlers.

## Migration ownership

Existing infrastructure and tenancy tables remain
managed by version-controlled SQL migrations.

Django manages its own framework tables and the
custom authentication account table.

SQL-managed models use unmanaged ORM mappings.

Django migration history resides in the
platform schema.

## Identity integration

The custom authentication account uses the
existing identity principal UUID as its primary
key and foreign key.

Authentication accounts do not duplicate
organizational memberships or business roles.

Customer organizational owners do not receive
global Django superuser privileges.

## Authentication lifecycle

Authentication remains disabled until the
credential lifecycle, principal verification,
session management and security controls are
implemented.

## Tenant transaction contract

Every tenant-scoped service must execute inside
an explicitly controlled tenant transaction.

The principal identifier must originate from
verified server-side authentication.

Tenant context is transaction-local.

Unexpected existing context and nested tenant
transactions are rejected.

Lazy database queries must not escape their
authorized transaction boundary.

## API contract

Public API endpoints are versioned.

Authentication is required by default.

Public endpoints require explicit permission
exceptions.

API errors follow a consistent JSON structure.

OpenAPI specifications are version-controlled
and validated during continuous integration.

## Observability

Requests receive server-generated correlation IDs.

Application logging uses structured JSON.

Credentials, request payloads and arbitrary
exception messages are excluded from logs.

Business auditing will be implemented separately.

## Testing and continuous integration

Unit tests verify application components.

Integration tests verify real database connections
and tenant-scoped domain services.

Existing PostgreSQL security tests remain mandatory.

Positive tenant fixtures are provisioned in a
disposable CI database.

Dependency and API contract validation are
performed during continuous integration.

## Consequences

Benefits:

- Reproducible development environments.
- Consistent application architecture.
- Database privilege separation.
- Preservation of tenant isolation.
- Explicit API compatibility boundaries.
- Automated regression detection.
- Controlled schema evolution.

Trade-offs:

- SQL and Django migration ordering requirements.
- Additional environment configuration.
- PostgreSQL-specific model integration.
- Explicit transaction lifecycle management.
- Additional testing responsibilities.

## Outstanding engineering work

- Secure account registration.
- Authentication and session lifecycle.
- Credential recovery and MFA.
- Authenticated tenant resolution.
- Account lifecycle audit events.
- Connection pooling.
- Containerized application deployment.
- TLS infrastructure.
- Centralized observability.
- Production secret management.
- Backup and disaster recovery.
- Load and concurrency testing.
