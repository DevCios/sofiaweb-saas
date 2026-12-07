#!/usr/bin/env bash
set -Eeuo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Ejecuta con sudo: sudo bash bootstrap_gonpe_admin.sh" >&2
  exit 1
fi

cd /mailu
compose=(docker compose --env-file mailu.env -f docker-compose.yml)
domains="$("${compose[@]}" exec -T admin flask mailu config-export domain.name)"
users="$("${compose[@]}" exec -T admin flask mailu config-export user.email)"
new_password="$(openssl rand -hex 32)"

umask 077
new_file="$(mktemp /root/mailu-admin-password.XXXXXX)"
password_updated=0
cleanup() {
  if [[ -f "${new_file}" ]]; then
    if [[ ${password_updated} -eq 1 ]]; then
      mv -f "${new_file}" /root/mailu-admin-password
      chmod 0600 /root/mailu-admin-password
    else
      rm -f "${new_file}"
    fi
  fi
}
trap cleanup EXIT
printf '%s\n' "${new_password}" > "${new_file}"
chmod 0600 "${new_file}"

if ! grep -Fq 'gon.pe' <<<"${domains}"; then
  "${compose[@]}" exec -T admin flask mailu domain gon.pe
fi

if grep -Fq 'postmaster@gon.pe' <<<"${users}"; then
  "${compose[@]}" exec -T admin flask mailu password postmaster gon.pe "${new_password}"
else
  "${compose[@]}" exec -T admin flask mailu admin postmaster gon.pe "${new_password}"
fi
password_updated=1

# The .test account's earlier password was disclosed; rotate it too if present.
if grep -Fq 'postmaster@prueba.test' <<<"${users}"; then
  "${compose[@]}" exec -T admin flask mailu password postmaster prueba.test "${new_password}"
fi

mv -f "${new_file}" /root/mailu-admin-password
trap - EXIT
unset new_password
chmod 0600 /root/mailu-admin-password
echo "MAILU_ADMIN_READY: postmaster@gon.pe"
echo "Password saved root-only in /root/mailu-admin-password. Do not share it."
