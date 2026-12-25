#!/bin/sh
# Runs once, when the database is created. The app gets its own user, because the owner of the tables could change them.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$APP_PASSWORD" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE clawback_app LOGIN PASSWORD :'password';
SQL
