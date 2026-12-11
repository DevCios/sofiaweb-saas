#!/usr/bin/env bash
set -Eeuo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INFRA_DIR="${REPO_DIR}/infrastructure/vps1"
ENV_FILE="${INFRA_DIR}/.env"
BRANCH="${GONPE_DEPLOY_BRANCH:-main}"
PROJECT="${GONPE_COMPOSE_PROJECT:-vps1}"

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

[[ -d "${REPO_DIR}/.git" ]] || fail "Este directorio no es un checkout Git: ${REPO_DIR}"
[[ -s "${ENV_FILE}" ]] || fail "Falta el archivo de entorno privado: ${ENV_FILE}"
command -v git >/dev/null || fail "Instala git antes de desplegar."
sudo docker info >/dev/null 2>&1 || fail "Docker no está disponible para sudo."
[[ "$(git -C "${REPO_DIR}" branch --show-current)" == "${BRANCH}" ]] || {
  fail "El checkout debe estar en la rama ${BRANCH}."
}

if [[ -n "$(git -C "${REPO_DIR}" status --porcelain)" ]]; then
  fail "El checkout tiene cambios locales. Guárdalos o descártalos antes de desplegar."
fi

echo "Actualizando ${BRANCH} desde origin..."
git -C "${REPO_DIR}" fetch origin "${BRANCH}"
git -C "${REPO_DIR}" pull --ff-only origin "${BRANCH}"

compose=(sudo docker compose --parallel 1 --project-name "${PROJECT}" --env-file "${ENV_FILE}" -f "${INFRA_DIR}/docker-compose.yml")

echo "Construyendo backend, worker, beat y frontend..."
"${compose[@]}" build backend celery_worker celery_beat frontend

echo "Recreando backend, worker y beat con el código actualizado..."
"${compose[@]}" up -d backend celery_worker celery_beat
sudo docker exec gonpe_backend alembic upgrade head

echo "Publicando frontend..."
"${compose[@]}" up -d frontend

echo "Validando la configuración Nginx del checkout..."
"${compose[@]}" run --rm --no-deps nginx nginx -t
"${compose[@]}" up -d --force-recreate nginx
sudo docker exec gonpe_nginx nginx -t
sudo docker exec gonpe_nginx nginx -s reload

echo "Estado de los servicios:"
"${compose[@]}" ps backend celery_worker celery_beat frontend nginx
echo "Salud pública:"
curl -fsS --max-time 15 https://gon.pe/health
echo
echo "GONPE_DEPLOY_OK"
