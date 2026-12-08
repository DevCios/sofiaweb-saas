#!/usr/bin/env bash
# Stage and promote the approved initial WordPress Core and managed plugin releases.
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Ejecuta como root." >&2; exit 1; }
ENV_FILE=/etc/gonpe/wp-runner.env
API=http://10.50.0.2:8450
CORE_VERSION=7.1.5
CORE_LOCALE=es_MX

[[ -s "$ENV_FILE" ]] || { echo "No existe $ENV_FILE." >&2; exit 1; }
set -a
# shellcheck disable=SC1091
source "$ENV_FILE"
set +a
[[ -n "${WP_RUNNER_API_TOKEN:-}" ]] || { echo "WP_RUNNER_API_TOKEN vacío." >&2; exit 1; }
ready=0
for _ in $(seq 1 15); do
  if curl -fsS --max-time 3 "$API/health" 2>/dev/null | grep -q 'gonpe-wp-runner'; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" -eq 1 ]] || {
  echo "El WP runner privado no responde en $API." >&2
  exit 1
}

post() {
  local endpoint="$1" payload="$2"
  curl -fsS --max-time 900 -X POST "$API$endpoint" \
    -H "Authorization: Bearer ${WP_RUNNER_API_TOKEN}" \
    -H 'Content-Type: application/json' \
    --data "$payload"
  printf '\n'
}

# Stage every artifact first; a download failure must not change the stable channels.
post /wp/releases/core/stage "{\"version\":\"${CORE_VERSION}\",\"locale\":\"${CORE_LOCALE}\"}"
post /wp/releases/plugins/stage '{"slug":"litespeed-cache","version":"7.9.3"}'
post /wp/releases/plugins/stage '{"slug":"wp-mail-smtp","version":"4.10.4"}'
post /wp/releases/plugins/stage '{"slug":"limit-login-attempts-reloaded","version":"3.4.4"}'

# Promote only after all downloads completed. Initialize both 'stable' and 'canary' channels
# so VPS 2 matches the seeded DB baseline and canary tenants never fail with missing channel errors.
for ch in stable canary; do
  post /wp/releases/core/promote "{\"version\":\"${CORE_VERSION}\",\"channel\":\"${ch}\"}"
  post /wp/releases/plugins/promote "{\"slug\":\"litespeed-cache\",\"version\":\"7.9.3\",\"channel\":\"${ch}\"}"
  post /wp/releases/plugins/promote "{\"slug\":\"wp-mail-smtp\",\"version\":\"4.10.4\",\"channel\":\"${ch}\"}"
  post /wp/releases/plugins/promote "{\"slug\":\"limit-login-attempts-reloaded\",\"version\":\"3.4.4\",\"channel\":\"${ch}\"}"
done

unset WP_RUNNER_API_TOKEN
echo 'WP_STABLE_RELEASES_READY'
