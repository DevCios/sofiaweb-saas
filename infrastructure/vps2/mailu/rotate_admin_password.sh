#!/usr/bin/env bash
set -Eeuo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Ejecuta con sudo: sudo bash rotate_admin_password.sh" >&2
  exit 1
fi

cd /mailu
compose=(docker compose --env-file mailu.env -f docker-compose.yml)
users="$("${compose[@]}" exec -T admin flask mailu config-export user.email)"
grep -Fq 'postmaster@prueba.test' <<<"${users}" || {
  echo "No existe postmaster@prueba.test; no se modificó nada." >&2
  exit 1
}

new_password="$(openssl rand -hex 32)"
new_file="$(mktemp /root/mailu-admin-password.XXXXXX)"
trap 'rm -f "${new_file}"' EXIT
umask 077
printf '%s\n' "${new_password}" > "${new_file}"
chmod 0600 "${new_file}"

"${compose[@]}" exec -T admin flask mailu password postmaster prueba.test "${new_password}"
mv -f "${new_file}" /root/mailu-admin-password
trap - EXIT
unset new_password
chmod 0600 /root/mailu-admin-password

echo "MAILU_ADMIN_PASSWORD_ROTATED"
