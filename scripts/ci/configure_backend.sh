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

RUNTIME_SECRET="$(openssl rand -hex 64)"
MIGRATION_SECRET="$(openssl rand -hex 64)"

cat > .env.runtime <<EOF
DJANGO_SETTINGS_MODULE=config.settings.development
DJANGO_SECRET_KEY=$RUNTIME_SECRET
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,testserver
DB_NAME=perodeai_commerce
DB_HOST=127.0.0.1
DB_PORT=5433
DB_PASSWORD=c6aceae4584e64b8e8e7b9e39ff237605622429b
DB_SSLMODE=disable
LOG_LEVEL=INFO
EOF

cat > .env.migration <<EOF
DJANGO_SETTINGS_MODULE=config.settings.migration
DJANGO_SECRET_KEY=$MIGRATION_SECRET
DB_NAME=perodeai_commerce
DB_HOST=127.0.0.1
DB_PORT=5433
DB_PASSWORD=1946f8c341024be6ce13196722bd28d86516d69a
DB_SSLMODE=disable
LOG_LEVEL=INFO
EOF

echo "CI backend environments configured."
