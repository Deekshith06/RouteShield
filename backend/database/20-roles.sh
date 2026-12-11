#!/bin/sh
set -eu

: "${POSTGRES_DB:?}"
: "${POSTGRES_USER:?}"
: "${NER_WEB_DB_PASSWORD:?}"
: "${NER_INGEST_DB_PASSWORD:?}"
: "${NER_WEATHER_DB_PASSWORD:?}"

psql --no-psqlrc --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" --file /opt/ner/database/roles.sql
