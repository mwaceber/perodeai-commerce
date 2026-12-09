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

    ./scripts/database/bootstrap.sh

Run the bootstrap once, then configure database
login passwords securely.

## Database security verification

    ./scripts/database/verify.sh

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