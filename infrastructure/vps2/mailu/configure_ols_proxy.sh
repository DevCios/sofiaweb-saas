#!/usr/bin/env bash
# Mueve HTTPS de Mailu detrás de OpenLiteSpeed sin tocar sus datos persistentes.
set -euo pipefail

CONF=/usr/local/lsws/conf/httpd_config.conf
VHOST_DIR=/usr/local/lsws/conf/vhosts/Mailu
VHOST_CONF=${VHOST_DIR}/vhconf.conf
MAILU_DIR=/mailu
BASE_COMPOSE=${MAILU_DIR}/docker-compose.yml
PUBLIC_OVERLAY=${MAILU_DIR}/docker-compose.public.yml
DISABLED_OVERLAY=${PUBLIC_OVERLAY}.disabled

[[ "$(id -u)" -eq 0 ]] || { echo "Ejecuta como root." >&2; exit 1; }
[[ -f "${CONF}" && -f "${BASE_COMPOSE}" && ( -f "${PUBLIC_OVERLAY}" || -f "${DISABLED_OVERLAY}" ) ]] || {
  echo "Falta la configuración actual de OLS o el overlay que publica Mailu en 443." >&2
  exit 1
}
[[ -s ${MAILU_DIR}/certs/cert.pem && -s ${MAILU_DIR}/certs/key.pem ]] || {
  echo "No se encontró el certificado TLS de Mailu." >&2; exit 1;
}
openssl x509 -in "${MAILU_DIR}/certs/cert.pem" -noout -checkhost mail.gon.pe >/dev/null || {
  echo "El certificado no cubre mail.gon.pe." >&2; exit 1;
}
curl -fsS --max-time 5 http://127.0.0.1:8080/webmail/ >/dev/null || {
  code=$?
  # Roundcube normally redirects unauthenticated users (HTTP 302), which curl -f accepts.
  echo "Mailu no responde en 127.0.0.1:8080." >&2; exit "${code}";
}

backup="/root/gonpe-mail-proxy-backup-$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "${backup}"
cp -a "${CONF}" "${backup}/httpd_config.conf"
if [[ -f ${PUBLIC_OVERLAY} ]]; then
  cp -a "${PUBLIC_OVERLAY}" "${backup}/docker-compose.public.yml"
else
  cp -a "${DISABLED_OVERLAY}" "${backup}/docker-compose.public.yml"
fi
if [[ -e ${VHOST_DIR} ]]; then cp -a "${VHOST_DIR}" "${backup}/Mailu"; fi

rollback() {
  status=$?
  if [[ ${status} -ne 0 ]]; then
    echo "Fallo detectado; restaurando la copia previa de OpenLiteSpeed y el binding HTTPS de Mailu." >&2
    cp -a "${backup}/httpd_config.conf" "${CONF}"
    rm -rf "${VHOST_DIR}"
    if [[ -d ${backup}/Mailu ]]; then cp -a "${backup}/Mailu" "${VHOST_DIR}"; fi
    systemctl restart lsws || true
    docker compose --project-name mailu --env-file "${MAILU_DIR}/mailu.env" \
      -f "${BASE_COMPOSE}" -f "${backup}/docker-compose.public.yml" up -d front || true
  fi
  exit "${status}"
}
trap rollback EXIT

install -d -o root -g root -m 0755 "${VHOST_DIR}/html"
cat > "${VHOST_CONF}" <<'EOF'
docRoot /usr/local/lsws/conf/vhosts/Mailu/html/
vhDomain mail.gon.pe
enableGzip 1

extprocessor mailu_front {
  type proxy
  address 127.0.0.1:8080
  maxConns 100
  initTimeout 60
  retryTimeout 0
  respBuffer 0
}

rewrite {
  enable 1
  rules <<<END_rules
RewriteRule ^/(admin|api)(/.*)?$ - [F,L]
RewriteCond %{REQUEST_URI} !^/\.well-known/acme-challenge/
RewriteCond %{HTTPS} !=on
RewriteRule ^/(.*)$ https://mail.gon.pe/$1 [R=301,L]
END_rules
}

context / {
  type proxy
  handler mailu_front
  addDefaultCharset off
}

vhssl {
  keyFile /mailu/certs/key.pem
  certFile /mailu/certs/cert.pem
  certChain 1
}
EOF
chmod 0644 "${VHOST_CONF}"

python3 - "${CONF}" <<'PY'
from pathlib import Path
import re
import sys

path = Path(sys.argv[1])
config = path.read_text()
if "virtualHost Mailu{" not in config and "virtualHost Mailu {" not in config:
    marker = re.search(r"virtualHost Example\s*\{", config)
    if not marker:
        raise SystemExit("No se encontró virtualHost Example para insertar el vhost Mailu.")
    config = config[:marker.start()] + (
        "virtualHost Mailu {\n"
        "    vhRoot /usr/local/lsws/conf/vhosts/Mailu/\n"
        "    allowSymbolLink 1\n"
        "    enableScript 0\n"
        "    restrained 1\n"
        "    configFile conf/vhosts/Mailu/vhconf.conf\n"
        "}\n\n"
    ) + config[marker.start():]

default_listener = re.search(r"listener Default\s*\{[^}]*\}", config, re.S)
if not default_listener:
    raise SystemExit("No se encontró el listener HTTP Default.")
block = default_listener.group(0)
if "map Mailu mail.gon.pe" not in block:
    block = block[:-1] + "    map Mailu mail.gon.pe\n}\n"
    config = config[:default_listener.start()] + block + config[default_listener.end():]

if not re.search(r"listener SSL\s*\{", config):
    config += (
        "\nlistener SSL {\n"
        "    address *:443\n"
        "    secure 1\n"
        "    keyFile /mailu/certs/key.pem\n"
        "    certFile /mailu/certs/cert.pem\n"
        "    certChain 1\n"
        "    map Mailu mail.gon.pe\n"
        "}\n"
    )
path.write_text(config)
PY

# Recreate only Mailu's front container with the base compose file, removing its
# public 443 binding while retaining public SMTP/IMAP and WireGuard API mappings.
docker compose --project-name mailu --env-file "${MAILU_DIR}/mailu.env" \
  -f "${BASE_COMPOSE}" up -d front
systemctl restart lsws

for attempt in $(seq 1 20); do
  status="$(curl -k -sS -o /dev/null -w '%{http_code}' --max-time 3 \
    --resolve mail.gon.pe:443:127.0.0.1 https://mail.gon.pe/webmail/ || true)"
  if [[ ${status} =~ ^(200|301|302|303)$ ]]; then break; fi
  sleep 2
done
[[ ${status} =~ ^(200|301|302|303)$ ]] || {
  echo "El proxy Mailu respondió HTTP ${status:-sin respuesta}." >&2; exit 1;
}
admin_status="$(curl -k -sS -o /dev/null -w '%{http_code}' --max-time 3 \
  --resolve mail.gon.pe:443:127.0.0.1 https://mail.gon.pe/admin/ || true)"
[[ ${admin_status} == 403 ]] || {
  echo "La ruta pública de administración no quedó bloqueada (HTTP ${admin_status})." >&2; exit 1;
}

if [[ -f ${PUBLIC_OVERLAY} ]]; then
  mv "${PUBLIC_OVERLAY}" "${DISABLED_OVERLAY}"
fi
trap - EXIT
printf 'MAILU_OLS_PROXY_READY https://mail.gon.pe/webmail/ HTTP=%s ADMIN=%s\n' "${status}" "${admin_status}"
printf 'Backup de reversión: %s\n' "${backup}"
