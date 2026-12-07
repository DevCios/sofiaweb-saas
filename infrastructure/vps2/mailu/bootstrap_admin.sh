#!/usr/bin/env bash
set -Eeuo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Ejecuta con sudo como: sudo bash bootstrap_admin.sh" >&2
  exit 1
fi

ROOT=/mailu
if [[ -s /root/mailu-admin-password ]]; then
  echo "Ya existe /root/mailu-admin-password; no se cambiará la contraseña." >&2
  exit 1
fi
cd "${ROOT}"
COMPOSE=(docker compose --env-file mailu.env -f docker-compose.yml)

domain_export="$("${COMPOSE[@]}" exec -T admin flask mailu config-export domain.name)"
if ! grep -Fq 'prueba.test' <<<"${domain_export}"; then
  "${COMPOSE[@]}" exec -T admin flask mailu domain prueba.test
fi

user_export="$("${COMPOSE[@]}" exec -T admin flask mailu config-export user.email)"
admin_password="$(openssl rand -hex 24)"
if grep -Fq 'postmaster@prueba.test' <<<"${user_export}"; then
  "${COMPOSE[@]}" exec -T admin flask mailu password postmaster prueba.test "${admin_password}"
else
  "${COMPOSE[@]}" exec -T admin flask mailu admin postmaster prueba.test "${admin_password}"
fi

umask 077
printf '%s\n' "${admin_password}" > /root/mailu-admin-password
unset admin_password
chmod 0600 /root/mailu-admin-password

echo "MAILU_ADMIN_CREATED: postmaster@prueba.test"
echo "Password saved in /root/mailu-admin-password (root-only). Do not share it."
