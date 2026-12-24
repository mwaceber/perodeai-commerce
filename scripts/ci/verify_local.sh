#!/usr/bin/env bash
# Run only against two freshly created loopback containers. Never use Compose,
# an existing volume, dotenv, a shared DB or credentials from the caller.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")/../.."
: "${TEST_CHROME:?set the local Chrome for Testing path}"
: "${TEST_CHROMEDRIVER:?set the matching driver path}"
[[ -x "$TEST_CHROME" && -x "$TEST_CHROMEDRIVER" ]]
python="$PWD/backend/.venv/bin/python"
[[ -x "$python" ]]
work=$(mktemp -d)
containers=()
cleanup() {
    for id in "${containers[@]}"; do docker stop -t 10 "$id" >/dev/null; done
}
trap cleanup EXIT
export DB_HOST=127.0.0.1 DB_NAME=perodeai_commerce DB_SSLMODE=disable
export CLICKPESA_ENABLED=0 LOG_LEVEL=WARNING GITHUB_ACTIONS=true
export DJANGO_SECRET_KEY CI_ADMIN_PASSWORD CI_OPERATOR_PASSWORD CI_WORKER_PASSWORD DB_PASSWORD
DJANGO_SECRET_KEY=$(openssl rand -hex 64)
CI_ADMIN_PASSWORD=$(openssl rand -hex 32)
CI_OPERATOR_PASSWORD=$(openssl rand -hex 32)
CI_WORKER_PASSWORD=$(openssl rand -hex 32)
DB_PASSWORD=$(openssl rand -hex 32)
migrator=$(openssl rand -hex 32)
new_cluster() {
    local id
    id=$(POSTGRES_PASSWORD="$CI_ADMIN_PASSWORD" docker run -d --rm \
        --tmpfs /var/lib/postgresql/data:rw,size=512m \
        -p 127.0.0.1::5432 -e POSTGRES_PASSWORD -e POSTGRES_USER=perodeai_admin \
        -e POSTGRES_DB="$1" postgres:16@sha256:a58e0deb74f7f4e9241cabc21dc18b9ba9d1e6d311fe099edbfd52fc8692c811)
    containers+=("$id")
    port=$(docker port "$id" 5432/tcp)
    [[ "$port" =~ ^127\.0\.0\.1:[0-9]+$ ]]
    port=${port##*:}
    for _ in {1..60}; do
        if docker exec "$id" pg_isready -h 127.0.0.1 -U perodeai_admin -d "$1" -q; then
            return
        fi
        sleep 1
    done
    echo 'Disposable PostgreSQL failed to start' >&2
    exit 1
}
new_cluster "$DB_NAME"
export DB_PORT="$port"
source_id=${containers[0]}
psql_ci() {
    docker exec -i -e PGOPTIONS="-c client_min_messages=warning" "$source_id" psql -Xq -U perodeai_admin -d "$DB_NAME" -v ON_ERROR_STOP=1 "$@"
}
psql_ci -c 'show server_version'
cat infrastructure/postgres/bootstrap/00[123]*.sql | psql_ci -1 -f -
files=(infrastructure/postgres/migrations/day003/*.sql)
checksum=$(sha256sum "${files[@]}" | sha256sum | cut -d ' ' -f1)
cat "${files[@]}" | psql_ci -v migration_sha256="$checksum" -1 -f -
# Pass generated secrets only over stdin.
{
    printf "\\\\set ci_worker_password %s\n" "$CI_WORKER_PASSWORD"
    printf "ALTER ROLE perodeai_app PASSWORD '%s';\n" "$DB_PASSWORD"
    printf "ALTER ROLE perodeai_migrator PASSWORD '%s';\n" "$migrator"
    printf "ALTER ROLE perodeai_tenant_operator PASSWORD '%s';\n" "$CI_OPERATOR_PASSWORD"
    cat infrastructure/postgres/bootstrap/004_worker_role.sql
} | psql_ci -1 -f -
(
    cd backend
    export DJANGO_SETTINGS_MODULE=config.settings.migration DB_PASSWORD="$migrator"
    "$python" manage.py check
    "$python" manage.py makemigrations --check --dry-run
    "$python" manage.py migrate --noinput --verbosity 0
    "$python" manage.py migrate portal 0006 --noinput --verbosity 0
    "$python" manage.py migrate accounts 0005 --noinput --verbosity 0
    "$python" manage.py migrate tenancy 0003 --noinput --verbosity 0
    "$python" manage.py migrate insights 0002 --noinput --verbosity 0
    "$python" manage.py migrate --noinput --verbosity 0
    echo "PASS rollback and reapply hash upgrade, invitation, report, counter, tracking, stock history, catalogue, branch stock, catalogue requests, receiving, day review, SKU history, planning, journey, budget, channel and review migrations"
)
security_checks() {
    for file in tests/security/database/test_*.sql; do
        psql_ci -f - < "$file" >/dev/null
        echo "PASS $file"
    done
}
security_checks
for file in backend/tests/sql/ci_{tenants,accounts}.sql; do psql_ci -f - < "$file" >/dev/null; done
export DJANGO_SETTINGS_MODULE=config.settings.development
export CI_TENANT_FIXTURES=1 CI_AUTH_FIXTURES=1 CI_BUSINESS_TESTS=1 CI_CATALOG_TESTS=1
export CI_INVENTORY_TESTS=1 CI_SALES_TESTS=1 CI_INTEGRITY_TESTS=1 CI_PROCUREMENT_TESTS=1
export CI_ACCOUNTING_TESTS=1 CI_INSIGHTS_TESTS=1
(
    cd backend
    "$python" manage.py spectacular --api-version v1 --validate --fail-on-warn --file "$work/openapi.yaml"
    cmp openapi.yaml "$work/openapi.yaml"
    "$python" -m pytest -q --tb=short --junitxml="$work/tests.xml" "$@"
    "$python" -c 'import sys,xml.etree.ElementTree as ET
if ET.parse(sys.argv[1]).find(".//skipped") is not None: sys.exit("Skipped tests")' "$work/tests.xml"
    if [[ "${RUN_PLAYWRIGHT:-}" == 1 ]]; then
        PERODEAI_BROWSER_FIXTURE=fresh-docker-16 "$python" -m browser.verify | tee "$work/browsers.log"
    fi

)
security_checks
psql_ci -f - < scripts/database/restore_checks.sql
echo 'PASS source reconciliation. Starting isolated restore.'
new_cluster postgres
target=${containers[1]}
target_psql() {
    docker exec -i "$target" psql -Xq -U perodeai_admin -v ON_ERROR_STOP=1 "$@"
}
docker exec "$source_id" pg_dumpall -U perodeai_admin --roles-only --no-role-passwords |
    sed '/^CREATE ROLE perodeai_admin;$/d' | target_psql -d postgres
docker exec "$source_id" pg_dump -U perodeai_admin -Fc "$DB_NAME" |
    docker exec -i "$target" pg_restore -U perodeai_admin --exit-on-error --create -d postgres
target_psql -d "$DB_NAME" < tests/security/database/test_foundation.sql >/dev/null
target_psql -d "$DB_NAME" < scripts/database/restore_checks.sql
PYTHONPATH=scripts/database "$python" - "$port" <<'PY'
import os, sys
import psycopg
from restore_drill import fingerprint

def inspect(port):
    with psycopg.connect(host="127.0.0.1", port=port, user="perodeai_admin",
                         password=os.environ["CI_ADMIN_PASSWORD"], dbname="perodeai_commerce",
                         options="-c default_transaction_read_only=on") as db:
        return fingerprint(db)

before = inspect(os.environ["DB_PORT"])
if before != inspect(sys.argv[1]):
    sys.exit("Restore data mismatch")
journals = before["commerce_finance", "journals"][0]
if not journals:
    sys.exit("No posted journals")
print(f"PASS restored {len(before)} tables, {journals} journals, grants and reconciliation")
PY
echo "Private test artifacts in $work"
