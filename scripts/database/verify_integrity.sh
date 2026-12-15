#!/usr/bin/env bash

set -Eeuo pipefail

ROOT_DIR="$(
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
)"

cd "$ROOT_DIR"

bash ./scripts/database/verify_sales.sh

echo "Running commercial integrity verification..."

sudo docker compose exec -T postgres \
    psql -X \
    -U perodeai_admin \
    -d perodeai_commerce \
    --set=ON_ERROR_STOP=1 \
    --file=- \
    < tests/security/database/test_integrity.sql

echo "All commercial security suites completed."