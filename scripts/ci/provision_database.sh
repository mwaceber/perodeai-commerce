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
set -o noclobber
: "${CI_ADMIN_PASSWORD:?}" "${CI_APP_PASSWORD:?}" "${CI_MIGRATOR_PASSWORD:?}"
: "${CI_OPERATOR_PASSWORD:?}"

cat > .env <<EOF
POSTGRES_DB=perodeai_commerce
POSTGRES_USER=perodeai_admin
POSTGRES_PASSWORD=$CI_ADMIN_PASSWORD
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
    --set=ci_app_password="$CI_APP_PASSWORD" \
    --set=ci_migrator_password="$CI_MIGRATOR_PASSWORD" \
    --set=ci_operator_password="$CI_OPERATOR_PASSWORD" <<'SQL'

SET password_encryption = 'scram-sha-256';

ALTER ROLE perodeai_app
    PASSWORD :'ci_app_password';

ALTER ROLE perodeai_migrator
    PASSWORD :'ci_migrator_password';

ALTER ROLE perodeai_tenant_operator
    PASSWORD :'ci_operator_password';

SQL

echo "Running infrastructure security verification..."

bash ./scripts/database/verify_tenancy.sh

echo "Database provisioning completed."
