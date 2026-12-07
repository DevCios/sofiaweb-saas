#!/usr/bin/env bash
# Add the public HTTPS edge to the isolated staging stack after TLS is ready.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/infrastructure/vps1/.env"
BASE="$ROOT/infrastructure/vps1/docker-compose.yml"
STAGING="$ROOT/infrastructure/vps1/docker-compose.staging.yml"
PUBLIC="$ROOT/infrastructure/vps1/docker-compose.staging-public.yml"
TLS_CONF="$ROOT/infrastructure/nginx/gonpe.staging.tls.conf"

for file in "$ENV_FILE" "$BASE" "$STAGING" "$PUBLIC" "$TLS_CONF"; do
  [ -f "$file" ] || { echo "Missing required file: $file" >&2; exit 1; }
done
[ -s /etc/letsencrypt/live/gon.pe/fullchain.pem ] || { echo "TLS certificate not found for gon.pe." >&2; exit 1; }
[ -s /etc/letsencrypt/live/gon.pe/privkey.pem ] || { echo "TLS private key not found for gon.pe." >&2; exit 1; }

if [ "$(id -u)" -eq 0 ]; then
  DOCKER=(docker)
else
  DOCKER=(sudo docker)
fi
COMPOSE=("${DOCKER[@]}" compose --parallel 1 --project-name gonpe-staging --env-file "$ENV_FILE" -f "$BASE" -f "$STAGING" -f "$PUBLIC")

"${COMPOSE[@]}" config --quiet
"${COMPOSE[@]}" up -d --build --remove-orphans --wait --wait-timeout 180
curl -fsS --resolve gon.pe:443:127.0.0.1 https://gon.pe/health
echo
echo "STAGING_HTTPS_READY: https://gon.pe"
