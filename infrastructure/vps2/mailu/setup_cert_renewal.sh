#!/usr/bin/env bash
# Instala Certbot webroot y mantiene sincronizado el certificado de Mailu/OLS.
set -euo pipefail

[[ "$(id -u)" -eq 0 ]] || { echo "Ejecuta como root." >&2; exit 1; }
VHOST_CONF=/usr/local/lsws/conf/vhosts/Mailu/vhconf.conf
WEBROOT=/var/www/letsencrypt
MAILU_CERT_DIR=/mailu/certs
DEPLOY_HOOK=/etc/letsencrypt/renewal-hooks/deploy/gonpe-mailu-ols.sh

[[ -s "${VHOST_CONF}" && -s "${MAILU_CERT_DIR}/cert.pem" && -s "${MAILU_CERT_DIR}/key.pem" ]] || {
  echo "Falta el vhost Mailu de OpenLiteSpeed o su certificado vigente." >&2; exit 1;
}
openssl x509 -in "${MAILU_CERT_DIR}/cert.pem" -noout -checkhost mail.gon.pe >/dev/null || {
  echo "El certificado vigente no cubre mail.gon.pe." >&2; exit 1;
}

cp -a "${VHOST_CONF}" "${VHOST_CONF}.bak-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -o root -g root -m 0755 "${WEBROOT}/.well-known/acme-challenge"
python3 - "${VHOST_CONF}" "${WEBROOT}" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
webroot = sys.argv[2]
config = path.read_text()
context = (
    "context /.well-known/acme-challenge/ {\n"
    "  type static\n"
    f"  location {webroot}/.well-known/acme-challenge/\n"
    "  allowBrowse 1\n"
    "}\n\n"
)
if "context /.well-known/acme-challenge/" not in config:
    marker = "context / {"
    if marker not in config:
        raise SystemExit("No se encontró el contexto / del proxy Mailu.")
    config = config.replace(marker, context + marker, 1)
if "RewriteCond %{REQUEST_URI} !^/\\.well-known/acme-challenge/" not in config:
    config = config.replace(
        "RewriteCond %{HTTPS} !=on",
        "RewriteCond %{REQUEST_URI} !^/\\.well-known/acme-challenge/\n"
        "RewriteCond %{HTTPS} !=on",
        1,
    )
path.write_text(config)
PY
systemctl restart lsws

probe="gonpe-acme-$(openssl rand -hex 8)"
printf '%s' "${probe}" > "${WEBROOT}/.well-known/acme-challenge/${probe}"
body="$(curl -fsS --max-time 5 --resolve mail.gon.pe:80:127.0.0.1 \
  "http://mail.gon.pe/.well-known/acme-challenge/${probe}")"
rm -f "${WEBROOT}/.well-known/acme-challenge/${probe}"
[[ "${body}" == "${probe}" ]] || {
  echo "OpenLiteSpeed no sirve el webroot ACME; se cancela sin reemplazar el certificado." >&2
  exit 1
}

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y certbot
install -d -o root -g root -m 0755 "$(dirname "${DEPLOY_HOOK}")"
cat > "${DEPLOY_HOOK}" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "${RENEWED_LINEAGE:-}" == "/etc/letsencrypt/live/mail.gon.pe" ]] || exit 0
install -o root -g root -m 0644 "${RENEWED_LINEAGE}/fullchain.pem" /mailu/certs/cert.pem
install -o root -g root -m 0600 "${RENEWED_LINEAGE}/privkey.pem" /mailu/certs/key.pem
systemctl restart lsws
docker compose --project-name mailu --env-file /mailu/mailu.env -f /mailu/docker-compose.yml restart front
EOF
chmod 0750 "${DEPLOY_HOOK}"

certbot certonly --webroot -w "${WEBROOT}" -d mail.gon.pe \
  --email lpalacioslapa@gmail.com --agree-tos --non-interactive \
  --deploy-hook "${DEPLOY_HOOK}"
install -o root -g root -m 0644 /etc/letsencrypt/live/mail.gon.pe/fullchain.pem "${MAILU_CERT_DIR}/cert.pem"
install -o root -g root -m 0600 /etc/letsencrypt/live/mail.gon.pe/privkey.pem "${MAILU_CERT_DIR}/key.pem"
systemctl restart lsws
docker compose --project-name mailu --env-file /mailu/mailu.env -f /mailu/docker-compose.yml restart front
systemctl enable --now certbot.timer

curl -kfsS --max-time 5 --resolve mail.gon.pe:443:127.0.0.1 \
  https://mail.gon.pe/webmail/ -o /dev/null
openssl x509 -in "${MAILU_CERT_DIR}/cert.pem" -noout -checkhost mail.gon.pe -enddate
systemctl is-active --quiet certbot.timer
printf 'MAIL_CERT_RENEWAL_READY\n'
