#!/usr/bin/env bash
# Start the isolated VPS1 staging stack. Run from anywhere as deployer.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="$ROOT/infrastructure/vps1/.env"
BASE="$ROOT/infrastructure/vps1/docker-compose.yml"
OVERLAY="$ROOT/infrastructure/vps1/docker-compose.staging.yml"

for file in "$ENV_FILE" "$BASE" "$OVERLAY"; do
  [ -f "$file" ] || { echo "Falta $file" >&2; exit 1; }
done
command -v docker >/dev/null || { echo "Docker no está instalado." >&2; exit 1; }

if [ "$(id -u)" -eq 0 ]; then
  DOCKER=(docker)
else
  DOCKER=(sudo docker)
fi
COMPOSE=("${DOCKER[@]}" compose --parallel 1 --project-name gonpe-staging --env-file "$ENV_FILE" -f "$BASE" -f "$OVERLAY")
"${COMPOSE[@]}" build
"${COMPOSE[@]}" up -d --remove-orphans --wait --wait-timeout 180
"${DOCKER[@]}" exec gonpe_backend alembic upgrade head

for _ in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:8000/health >/dev/null && curl -fsS http://127.0.0.1:3000/ >/dev/null; then
    echo "STAGING_READY"
    echo "Panel/API bound to loopback: http://127.0.0.1:3000 and http://127.0.0.1:8000"
    exit 0
  fi
  sleep 2
done

echo "Los contenedores iniciaron, pero no se confirmó salud. Revisa: docker compose --project-name gonpe-staging --env-file $ENV_FILE -f $BASE -f $OVERLAY ps" >&2
exit 1
