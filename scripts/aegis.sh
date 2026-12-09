#!/usr/bin/env bash
# Linux/macOS/WSL equivalent of scripts/aegis.ps1 (init | up [lite|demo|full] | down | status | logs | demo ...).
set -euo pipefail
cd "$(dirname "$0")/.."
secret() { head -c 48 /dev/urandom | base64 | tr -d '+/=\n' | cut -c1-"${1:-43}"; }
profiles() { case "${1:-demo}" in lite) ;; demo) echo "--profile obs --profile demo" ;; full) echo "--profile obs --profile demo --profile ml" ;; *) echo "unknown preset" >&2; exit 2 ;; esac; }
cmd="${1:-help}"; shift || true
case "$cmd" in
  init)
    [ -f .env ] && { echo ".env already exists"; exit 0; }
    sed -e "s|^AEGIS_JWT_SECRET=$|AEGIS_JWT_SECRET=$(secret 48)|" \
        -e "s|^AEGIS_ALERT_WEBHOOK_SECRET=$|AEGIS_ALERT_WEBHOOK_SECRET=$(secret)|" \
        -e "s|^AEGIS_WARDEN_TOKEN=$|AEGIS_WARDEN_TOKEN=$(secret)|" \
        -e "s|^MERIDIAN_ADMIN_TOKEN=$|MERIDIAN_ADMIN_TOKEN=$(secret)|" \
        -e "s|^GRAFANA_ADMIN_PASSWORD=$|GRAFANA_ADMIN_PASSWORD=$(secret 18)|" \
        -e "s|^AEGIS_BOOTSTRAP_ADMIN_PASSWORD=$|AEGIS_BOOTSTRAP_ADMIN_PASSWORD=$(secret 18)|" .env.example > .env
    echo "created .env; demo user password: $(grep ^AEGIS_BOOTSTRAP_ADMIN_PASSWORD= .env | cut -d= -f2)" ;;
  up) [ -f .env ] || "$0" init; docker compose $(profiles "${1:-demo}") up -d --build; echo "UI http://localhost:8080" ;;
  down) docker compose --profile obs --profile demo --profile ml down ;;
  status) docker compose --profile obs --profile demo --profile ml ps ;;
  logs) docker compose --profile obs --profile demo --profile ml logs -f --tail 200 "$@" ;;
  demo) docker compose exec warden aegis demo "$@" ;;  # inject <service> <fault> | reset [service]
  *) sed -n '2p' "$0" ;;
esac
