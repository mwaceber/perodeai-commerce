#!/usr/bin/env bash

set -Eeou pipefail

ROOT_DIR="$(
cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd 
)"

cd "$ROOT_DIR"

BOOTSTRAP_DIR="infrastructure/postgres/bootstrap"

FILES=(
    "001_roles.sql"
    "002_schemas.sql"
    "003_privileges.sql"
)

echo "Checking Bootstrap Files..."

for file in "${FILES[@]}"; do
    if [[ ! -s "$BOOTSTRAP_DIR/$file" ]]; then
        echo "Missing or empty file: $file" >&2
        exit 1
    fi
done

echo "Checking PostgreSQL availability..."

sudo docker compose exec -T postgres \
    pg_isready \
    -U perodeai_admin \
    -d perodeai_commerce

echo "Applying Database Infrastructure"

cat \
    "$BOOTSTRAP_DIR/001_roles.sql" \
    "$BOOTSTRAP_DIR/002_schemas.sql" \
    "$BOOTSTRAP_DIR/003_privileges.sql" |
    sudo docker compose exec -T postgres \
        psql \
        -X \
        -U perodeai_admin \
        -d perodeai_commerce \
        --set=ON_ERROR_STOP=1 \
        --single-transaction \
        --file=-

echo "Database Bootstrap Completed Successfully."