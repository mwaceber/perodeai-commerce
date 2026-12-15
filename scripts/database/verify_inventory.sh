#!/usr/bin/env bash

set -Eeuo pipefail

ROOT_DIR="$(
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
)"

cd "$ROOT_DIR"

bash ./scripts/database/verify_catalog.sh

echo "Running inventory security verification..."

sudo docker compose exec -T postgres \
    psql \
    -X \
    -U perodeai_admin \
    -d perodeai_commerce \
    --set=ON_ERROR_STOP=1 \
    --file=- \
    < tests/security/database/test_inventory.sql

echo "All PerodeAI database security suites completed."