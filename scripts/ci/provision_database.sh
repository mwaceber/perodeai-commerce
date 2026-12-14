#!/usr/bin/env bash

set -Eeuo pipefail

if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
    echo "This script is restricted to GitHub Actions CI."
    exit 1
fi

ROOT_DIR="$(
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
)"

cd "$ROOT_DIR"

umask 077

cat > .env <<'EOF'
POSTGRES_DB=perodeai_commerce
POSTGRES_USER=perodeai_admin
POSTGRES_PASSWORD=179948a41934cc4e58850b34db7ba17c15c6bc2b
POSTGRES_PORT=5433
EOF

echo "Starting disposable PostgreSQL infrastructure..."

sudo docker compose up -d --wait

echo "Applying Day 002 infrastructure..."

bash ./scripts/database/bootstrap.sh

echo "Applying Day 003 infrastructure..."

bash ./scripts/database/migrate_day003.sh

echo "Configuring disposable database credentials..."

sudo docker compose exec -T postgres \
    psql \
    -X \
    -U perodeai_admin \
    -d perodeai_commerce \
    --set=ON_ERROR_STOP=1 \
    --set=ci_operator_password="$CI_OPERATOR_PASSWORD" <<'SQL'

SET password_encryption = 'scram-sha-256';

ALTER ROLE perodeai_app
    PASSWORD 'c6aceae4584e64b8e8e7b9e39ff237605622429b';

ALTER ROLE perodeai_migrator
    PASSWORD '1946f8c341024be6ce13196722bd28d86516d69a';

ALTER ROLE perodeai_tenant_operator
    PASSWORD :'ci_operator_password';

SQL

echo "Running infrastructure security verification..."

bash ./scripts/database/verify_tenancy.sh

echo "Database provisioning completed."
