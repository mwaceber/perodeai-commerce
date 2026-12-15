# PerodeAI Commerce

An intelligent commerce operating platform developed
by PerodeAI Company.

## Development commencement

December 8, 2026

## Developed by

Francis Francis

## Core capabilities

- Business operations
- Business intelligence
- Predictive intelligence
- Prescriptive intelligence
- Customer acquisition and conversion

## Local development infrastructure

- Ubuntu Linux
- Docker Engine
- Docker Compose
- PostgreSQL 16

## Start the database

1. Create .env using .env.example as a reference.
2. Configure a secure PostgreSQL password.
3. Run: sudo docker compose up -d --wait
4. Verify: sudo docker compose ps

## Database architecture

PerodeAI Commerce uses PostgreSQL 16 with a
schema-oriented modular architecture.

### Shared platform

- platform
- identity
- tenancy

### Commerce domains

- commerce_catalog
- commerce_sales
- commerce_inventory
- commerce_finance
- commerce_crm
- commerce_procurement

### Intelligence domains

- analytics
- ml
- decisions
- ai

### Governance and operations

- governance
- operations

## Database roles

- perodeai_admin: infrastructure administration
- perodeai_owner: non-login database object owner
- perodeai_migrator: controlled migration authority
- perodeai_app: restricted application runtime

## Infrastructure provisioning

Initial provisioning for a fresh development database:

    bash ./scripts/database/bootstrap.sh

Run the bootstrap once, then configure database
login passwords securely.

## Database security verification

    bash ./scripts/database/verify.sh

## Database security principles

- Least-privilege access
- Deny-by-default object permissions
- Separation of ownership and runtime access
- Tenant-aware relational constraints
- Row-Level Security where applicable
- Explicit migration authorization
- Secure credential management
- Version-controlled database infrastructure

## Development progress

- Day 001: Development infrastructure
- Day 002: Database architecture and access control.

## Multi-tenancy architecture

PerodeAI Commerce uses shared PostgreSQL
infrastructure with organization-scoped data.

### Organizational entities

- identity.principals
- tenancy.organizations
- tenancy.roles
- tenancy.role_permissions
- tenancy.memberships
- tenancy.branches
- tenancy.branch_assignments

### Security architecture

- Organization-specific memberships
- Role-based access control
- Branch-level access restrictions
- PostgreSQL Row-Level Security
- Tenant-aware composite foreign keys
- Transaction-local tenant context
- Restricted tenant provisioning functions

### Tenant provisioning role

perodeai_tenant_operator is a restricted database
role responsible for controlled organization
provisioning and membership lifecycle operations.

It must not be used by the ordinary application
runtime.

### Day 003 infrastructure migration

Apply once after the Day 002 infrastructure:

    bash ./scripts/database/migrate_day003.sh

Configure the tenant operator password securely
after successful migration.

### Database verification

Run the complete foundation and tenancy tests:

    bash ./scripts/database/verify_tenancy.sh

Test fixtures are rolled back after verification.

### Architectural decisions

See:

    docs/architecture/ADR-001-multi-tenancy.md

### Day 003 development milestone

- Multi-tenant organizational architecture
- Identity principal registry
- Organizational roles and permissions
- Membership lifecycle
- Branch management
- Branch access assignments
- Tenant context
- Row-Level Security
- Controlled provisioning
- Automated tenant isolation testing


## Backend architecture

PerodeAI Commerce uses a modular Django backend
with Django REST Framework and PostgreSQL 16.

### Backend technology

- Python 3.13
- uv
- Django 5.2 LTS
- Django REST Framework
- Psycopg
- Gunicorn
- drf-spectacular
- Pytest
- Ruff

### Backend setup

From the backend directory:

    uv python install 3.13
    uv sync --locked

Create the runtime and migration environment files
using their respective example files.

Never commit actual environment credentials.

### Database migrations

Apply infrastructure migrations before Django
migrations.

From the backend directory:

    uv run --locked --env-file .env.migration \
        python manage.py migrate

### Start the development backend

    uv run --locked --env-file .env.runtime \
        python manage.py runserver 127.0.0.1:8000

### Operational endpoints

- GET /api/v1/health/live/
- GET /api/v1/health/ready/

Development documentation:

- /api/v1/schema/
- /api/v1/docs/

### Backend verification

    uv run --locked ruff check .

    uv run --locked ruff format --check .

    uv run --locked --env-file .env.runtime \
        python -m pytest

Fixture-dependent integration tests run in the
disposable GitHub Actions database.

### Identity architecture

Authentication accounts reference the existing
global principal UUID.

Organizational authorization remains governed
by the tenancy infrastructure.

Authentication is intentionally disabled until
the account security lifecycle is implemented.

### Continuous integration

GitHub Actions verifies:

- Locked dependencies.
- Code quality.
- Database provisioning.
- Database security.
- Django migrations.
- Unit tests.
- Integration tests.
- Tenant isolation.
- OpenAPI documentation.
- Known runtime dependency vulnerabilities.

### Architecture documentation

- docs/architecture/ADR-001-multi-tenancy.md
- docs/architecture/ADR-002-backend-architecture.md

### Development milestone

Day 004: Production backend architecture.


## Authentication architecture

PerodeAI Commerce uses:

- Django authentication.
- Argon2id password hashing.
- Server-side PostgreSQL sessions.
- Email activation.
- Single-use password recovery tokens.
- CSRF protection.
- Database-backed rate limiting.
- Session generation-based invalidation.
- Trusted organizational resolution.

## Account operator environment

Create backend/.env.operator using its example file.

Never expose operator credentials to the ordinary
HTTP application.

## Invite a development account

There is no pre-created development account. Use any valid email address
you control, and use that same address when the catalogue smoke script asks
for an email.

From `backend`, invite the account:

    uv run --locked --env-file .env.operator \
        python manage.py invite_account \
        you@example.com

In development, the activation email is written to `backend/.mailbox`.
Activate the account using its token at `/api/v1/auth/activate/` and set a
password of at least 15 characters. Then run `scripts/smoke/catalog_demo.py`
and enter the same email and password.

## Account status administration

    uv run --locked --env-file .env.operator \
        python manage.py set_account_status \
        PRINCIPAL_UUID disabled

Use enabled to reactivate an account.

## Authentication endpoints

- GET /api/v1/auth/csrf/
- POST /api/v1/auth/activate/
- POST /api/v1/auth/login/
- POST /api/v1/auth/logout/
- GET /api/v1/auth/me/
- POST /api/v1/auth/password/change/
- POST /api/v1/auth/password/reset/request/
- POST /api/v1/auth/password/reset/confirm/

## Organization endpoints

- GET /api/v1/organizations/
- GET /api/v1/organizations/{organization_id}/

## Database security verification

    bash ./scripts/database/verify_auth.sh

## Authentication maintenance

    uv run --locked --env-file .env.operator \
        python manage.py cleanup_auth

    uv run --locked --env-file .env.runtime \
        python manage.py clearsessions

## Architecture documentation

- ADR-001: Multi-tenant architecture.
- ADR-002: Backend architecture.
- ADR-003: Authentication and identity security.

## Development milestone

Day 005: Identity, authentication, session security
and trusted organizational resolution.

## Business onboarding and organization management

PerodeAI Commerce supports authenticated business
registration and organizational administration.

### Business onboarding

- Atomic organization creation.
- Primary owner membership.
- Initial operational branch.
- Organization settings.
- Principal-scoped idempotency keys.

### Organizational administration

- Employee invitations.
- Email-bound invitation acceptance.
- Membership role management.
- Branch access assignments.
- Tenant-specific membership revocation.
- Branch creation and deactivation.
- Protected two-party ownership transfer.
- Organizational lifecycle audit events.

### Database management

Day 006 database changes are applied through
the tenancy business management migration.

From backend:

    uv run --locked --env-file .env.migration \
        python manage.py migrate

### Database security verification

From the repository root:

    bash ./scripts/database/verify_business.sh

This includes the database foundation, tenancy,
authentication and business management suites.

### Business onboarding API

    POST /api/v1/organizations/onboard/

Requires an authenticated session, CSRF protection
and an Idempotency-Key UUID header.

### Organizational management API

See backend/openapi.yaml for the complete
settings, invitations, membership, branches,
ownership and audit event API contracts.

### Architecture documentation

- ADR-001: Multi-tenant architecture.
- ADR-002: Backend architecture.
- ADR-003: Authentication security.
- ADR-004: Business onboarding and management.

### Development milestone

Day 006: Business onboarding and organizational
management.

## Product catalogue architecture

PerodeAI Commerce uses an organization-scoped
product catalogue with separate parent products
and sellable variants.

### Catalogue capabilities

- Hierarchical product categories.
- Product and variant lifecycle management.
- Tenant-scoped SKUs and alternative identifiers.
- Standard measurement units.
- Typed configurable product attributes.
- Immutable historical pricing revisions.
- Restricted acquisition cost access.
- Supplier and sourcing relationships.
- Pending product media metadata.
- Product search and filtering.
- Catalogue-specific authorization.
- Organizational audit events.

### Catalogue migrations

From backend:

    uv run --locked --env-file .env.migration \
        python manage.py migrate

### Catalogue API

    /api/v1/organizations/{organization_id}/catalog/

See backend/openapi.yaml for the API contracts.

### Database verification

From the repository root:

    bash ./scripts/database/verify_catalog.sh

This includes all previous infrastructure,
tenancy, authentication and business management
database verification suites.

### Local catalogue smoke test

With the development backend running:

    python3 scripts/smoke/catalog_demo.py

The script creates clearly labelled development
records and archives its test product.

### Important commercial boundaries

Catalogue prices are not historical sales prices.

Reference acquisition costs are not actual
inventory valuations.

Catalogue sellability does not establish
stock availability.

Inventory quantities and movements are implemented
in the inventory domain.

### Architecture documentation

See docs/architecture/ADR-005-product-catalogue.md.

### Development milestone

Day 007: Product catalogue architecture.

## Inventory management engine

PerodeAI Commerce maintains an append-only
stock movement ledger and a transactional
inventory balance projection.

### Inventory capabilities

- Organization and branch-owned warehouses.
- Variant-specific inventory items.
- Batch and expiration tracking.
- Exact decimal stock quantities.
- Stock receipts and withdrawals.
- Atomic warehouse transfers.
- Controlled stock adjustments.
- Stock reservations and consumption.
- Reservation release and expiry processing.
- Moving weighted-average valuation.
- Replenishment thresholds.
- Transactional idempotency.
- Inventory reconciliation.
- Branch-restricted inventory authorization.

### Inventory API

    /api/v1/organizations/{organization_id}/inventory/

Inventory command endpoints require an
Idempotency-Key UUID header.

The API specification is available in:

    backend/openapi.yaml

### Inventory database migrations

From backend:

    uv run --locked --env-file .env.migration \
        python manage.py migrate

### Database security verification

From the repository root:

    bash ./scripts/database/verify_inventory.sh

### Development inventory smoke test

With the development backend running:

    python3 scripts/smoke/inventory_demo.py

The smoke test creates development inventory
and supports explicit compensating cleanup.

### Important boundaries

Inventory withdrawals do not represent sales.

Catalogue reference cost does not determine
inventory acquisition valuation.

Reservation expiry requires explicit processing
until the scheduled worker is implemented.

### Architecture documentation

See docs/architecture/ADR-006-inventory-engine.md.

### Development milestone

Day 008: Inventory management engine.

## Sales and commercial transaction engine

PerodeAI Commerce connects catalogue pricing,
physical inventory and commercial transactions
through an atomic sales engine.

### Commercial capabilities

- Organization- and branch-owned sales.
- Initial customer registry.
- Historical product and price snapshots.
- Line-level and transaction-level discounts.
- Draft and confirmed transactions.
- Atomic inventory withdrawal.
- Reservation-backed checkout.
- Internal sequential receipt numbering.
- Mixed and partial payment records.
- Outstanding balance calculation.
- Merchandise returns.
- Controlled monetary refunds.
- Historical cost of goods sold.
- Gross-profit reporting.
- Commercial audit events.
- Transactional idempotency.
- Cross-domain reconciliation.

### Sales API

    /api/v1/organizations/{organization_id}/sales/

Every mutation requires an authenticated session,
CSRF protection and a UUID Idempotency-Key header.

### Database migrations

From backend:

    uv run --locked --env-file .env.migration \
        python manage.py migrate

### Database security verification

From the repository root:

    bash ./scripts/database/verify_sales.sh

This includes all previous database security
and commercial verification suites.

### Development smoke test

With the development backend running:

    python3 scripts/smoke/sales_demo.py

The smoke test creates a separate development
organization with fictional commercial data.

### Commercial boundaries

Payment records do not independently establish
payment provider settlement.

Internal receipt references are not certified
fiscal receipts.

Gross profit is not net business profit.

Full financial accounting and taxation are
implemented separately.

### Architecture documentation

See docs/architecture/ADR-007-sales-engine.md.

### Development milestone

Day 009: Sales and commercial transaction engine.

## Commercial transaction integrity

Day 010 introduces cross-domain reliability,
transaction retries, reservation binding,
linked inventory reversals, transactional
outbox processing and operational reconciliation.

### Background worker

From backend:

    uv run --locked --env-file .env.worker \
        python -m apps.integrity.worker

Execute one maintenance cycle:

    uv run --locked --env-file .env.worker \
        python -m apps.integrity.worker --once

The worker uses its dedicated restricted
perodeai_worker database role.

### Database verification

From the repository root:

    bash ./scripts/database/verify_integrity.sh

### Operational report

    sudo docker compose exec -T postgres \
      psql -X -U perodeai_admin \
      -d perodeai_commerce \
      --file=- \
      < scripts/database/integrity_report.sql

### API benchmark

    python3 -m scripts.benchmarks.commercial_baseline \
        --samples 30

### Architecture and recovery

See:

- docs/architecture/ADR-008-commercial-integrity.md
- docs/runbooks/commercial-recovery.md

### Development milestone

Day 010: Commercial transaction integrity.

## Procurement and supplier management

PerodeAI Commerce manages supplier purchasing,
physical deliveries, landed acquisition costs
and supplier financial obligations.

### Procurement capabilities

- Supplier commercial profiles.
- Historical supplier quotations.
- Purchase orders and purchasing approval.
- Partial and complete goods receipts.
- Atomic inventory receipt posting.
- Attributable landed-cost allocation.
- Matched supplier invoices.
- Partial and complete supplier payments.
- Physical purchase returns.
- Confirmed supplier credits.
- Outstanding supplier obligations.
- Supplier performance information.
- Procurement idempotency.
- Transactional outbox integration.
- Cross-domain commercial reconciliation.

### Procurement API

    /api/v1/organizations/{organization_id}/procurement/

Every mutation requires an authenticated session,
CSRF protection and a UUID Idempotency-Key header.

### Database verification

    bash ./scripts/database/verify_procurement.sh

### Development smoke test

    python3 scripts/smoke/procurement_demo.py

Use an isolated development organization
and an empty inventory lot.

### Architecture

See docs/architecture/ADR-009-procurement-engine.md.

### Development milestone

Day 011: Procurement and supplier management.