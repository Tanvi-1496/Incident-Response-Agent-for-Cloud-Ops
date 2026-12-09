#!/bin/sh
# Creates the Meridian demo database on first start. Runs once (empty data directory only).
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<SQL
CREATE ROLE meridian LOGIN PASSWORD '${MERIDIAN_DB_PASSWORD}';
CREATE DATABASE meridian OWNER meridian;
SQL
