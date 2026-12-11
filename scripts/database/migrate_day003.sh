#!/usr/bin/env bash

set -Eeuo pipefail

ROOT_DIR="$(
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
)"

cd "$ROOT_DIR"

MIGRATION_DIR="infrastructure/postgres/migrations/day003"

FILES=(
    "$MIGRATION_DIR/001_operator.sql"
    "$MIGRATION_DIR/002_entities.sql"
    "$MIGRATION_DIR/003_authorization.sql"
    "$MIGRATION_DIR/004_provisioning.sql"
    "$MIGRATION_DIR/005_privileges.sql"
)

echo "Validating Day 003 Migration files...."

for file in "${FILES[@]}"; do
    if [[ ! -s "$file" ]]; then
        echo "Missing or empty migration: $file" >&2
        exit 1
    fi
done

echo "Calculating migration checksum....."

MIGRATION_SHA256="$(
    sha256sum "${FILES[@]}" |
        sha256sum |
        cut -d ' ' -f 1
)"

echo "Checking PostgreSQL availability...."

sudo docker compose exec -T postgres \
    pg_isready \
    -U perodeai_admin \
    -d perodeai_commerce

echo "Applying Infrastructure migrations from Day 003...."

cat "${FILES[@]}" |
    sudo docker compose exec -T postgres \
        psql \
        -X \
        -U perodeai_admin \
        -d perodeai_commerce \
        --set=ON_ERROR_STOP=1 \
        --set=migration_sha256="$MIGRATION_SHA256" \
        --single-transaction \
        --file=-

echo "Day 003 migration completed successfully."
echo "Migration checksum: $MIGRATION_SHA256"
