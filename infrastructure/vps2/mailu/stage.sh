#!/usr/bin/env bash
set -Eeuo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Ejecuta este script con sudo: sudo bash stage.sh" >&2
  exit 1
fi

SOURCE_HOME="/home/deployer"
if [[ -n ${SUDO_USER:-} && -d "/home/${SUDO_USER}" ]]; then
  SOURCE_HOME="/home/${SUDO_USER}"
fi
ROOT=/mailu

for file in docker-compose.yml mailu.env.example; do
  [[ -f "${SOURCE_HOME}/${file}" ]] || {
    echo "Falta ${SOURCE_HOME}/${file}; primero copia los archivos de staging al VPS2." >&2
    exit 1
  }
done

install -d -m 0750 "${ROOT}" "${ROOT}/certs" "${ROOT}/data" "${ROOT}/dkim" \
  "${ROOT}/mail" "${ROOT}/mailqueue" "${ROOT}/filter" "${ROOT}/redis" \
  "${ROOT}/webmail" "${ROOT}/overrides/nginx" "${ROOT}/overrides/dovecot" \
  "${ROOT}/overrides/postfix" "${ROOT}/overrides/rspamd" "${ROOT}/overrides/roundcube"

install -m 0644 "${SOURCE_HOME}/docker-compose.yml" "${ROOT}/docker-compose.yml"
if [[ ! -e "${ROOT}/mailu.env" ]]; then
  install -m 0600 "${SOURCE_HOME}/mailu.env.example" "${ROOT}/mailu.env"
fi
# Files copied from Windows may use CRLF; normalize before exact safety checks.
sed -i 's/\r$//' "${ROOT}/mailu.env"

grep -qx 'DOMAIN=prueba.test' "${ROOT}/mailu.env" || {
  echo "El entorno no tiene DOMAIN=prueba.test; revisa /mailu/mailu.env para no cambiar una instalación existente." >&2
  exit 1
}
grep -qx 'HOSTNAMES=mail.prueba.test' "${ROOT}/mailu.env" || {
  echo "El entorno no tiene HOSTNAMES=mail.prueba.test; revisa /mailu/mailu.env." >&2
  exit 1
}
grep -qx 'MAIL_BIND_ADDRESS=127.0.0.1' "${ROOT}/mailu.env" || {
  echo "Por seguridad, el staging debe vincular el correo a 127.0.0.1." >&2
  exit 1
}

if grep -q '^SECRET_KEY=CHANGE_ME_' "${ROOT}/mailu.env"; then
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$(openssl rand -hex 32)|" "${ROOT}/mailu.env"
fi
if grep -q '^API_TOKEN=CHANGE_ME_' "${ROOT}/mailu.env"; then
  sed -i "s|^API_TOKEN=.*|API_TOKEN=$(openssl rand -hex 32)|" "${ROOT}/mailu.env"
fi
chmod 0600 "${ROOT}/mailu.env"

if [[ ! -s "${ROOT}/certs/cert.pem" || ! -s "${ROOT}/certs/key.pem" ]]; then
  openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
    -keyout "${ROOT}/certs/key.pem" -out "${ROOT}/certs/cert.pem" \
    -subj '/CN=mail.prueba.test' \
    -addext 'subjectAltName=DNS:mail.prueba.test' >/dev/null 2>&1
  chmod 0644 "${ROOT}/certs/cert.pem"
  chmod 0600 "${ROOT}/certs/key.pem"
fi

cd "${ROOT}"
docker compose --env-file mailu.env -f docker-compose.yml config --quiet
docker compose --env-file mailu.env -f docker-compose.yml up -d
docker compose --env-file mailu.env -f docker-compose.yml ps

echo "Mailu staging levantado. Puertos SMTP/IMAP solo están publicados en 127.0.0.1; API en 10.50.0.2:8444."
echo "Certificado autofirmado de staging: no sirve para uso público."
