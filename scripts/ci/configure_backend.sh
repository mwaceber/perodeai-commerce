#!/usr/bin/env bash

set -Eeuo pipefail

if [[ "${GITHUB_ACTIONS:-}" != "true" ]]; then
    echo "This script is restricted to GitHub Actions CI."
    exit 1
fi

ROOT_DIR="$(
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
)"

cd "$ROOT_DIR/backend"

umask 077
set -o noclobber
: "${CI_APP_PASSWORD:?}" "${CI_MIGRATOR_PASSWORD:?}"

RUNTIME_SECRET="$(openssl rand -hex 64)"
MIGRATION_SECRET="$(openssl rand -hex 64)"
echo "::add-mask::$RUNTIME_SECRET"
echo "::add-mask::$MIGRATION_SECRET"

cat > .env.runtime <<EOF
DJANGO_SETTINGS_MODULE=config.settings.development
DJANGO_SECRET_KEY=$RUNTIME_SECRET
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,testserver
DB_NAME=perodeai_commerce
DB_HOST=127.0.0.1
DB_PORT=5433
DB_PASSWORD=$CI_APP_PASSWORD
DB_SSLMODE=disable
LOG_LEVEL=INFO
EOF

cat > .env.migration <<EOF
DJANGO_SETTINGS_MODULE=config.settings.migration
DJANGO_SECRET_KEY=$MIGRATION_SECRET
DB_NAME=perodeai_commerce
DB_HOST=127.0.0.1
DB_PORT=5433
DB_PASSWORD=$CI_MIGRATOR_PASSWORD
DB_SSLMODE=disable
LOG_LEVEL=INFO
EOF

echo "CI backend environments configured."
