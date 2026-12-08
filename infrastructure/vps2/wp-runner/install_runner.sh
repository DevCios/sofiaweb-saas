#!/usr/bin/env bash
# Instala WP-CLI y el runner privado para el plano de hosting GON.PE.
# Ejecutar como root en VPS 2 después de copiar este directorio.
set -euo pipefail

SOURCE_DIR="${WP_RUNNER_SOURCE_DIR:-/home/deployer/gonpe-wp-runner}"
RUNNER_DIR="/opt/gonpe-wp-runner"
ENV_DIR="/etc/gonpe"
ENV_FILE="${ENV_DIR}/wp-runner.env"

[[ "$(id -u)" -eq 0 ]] || { echo "Ejecuta este script como root." >&2; exit 1; }
[[ -f "${SOURCE_DIR}/app.py" ]] || { echo "No existe ${SOURCE_DIR}/app.py" >&2; exit 1; }
ip -4 addr show dev wg0 | grep -q '10\.50\.0\.2/24' || {
  echo "wg0 no tiene 10.50.0.2/24; se cancela para evitar escuchar en una interfaz pública." >&2
  exit 1
}

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y python3-venv curl ca-certificates

install -d -o root -g root -m 0755 "${RUNNER_DIR}"
cp -a "${SOURCE_DIR}/." "${RUNNER_DIR}/"
chown -R root:root "${RUNNER_DIR}"
chmod 0755 "${RUNNER_DIR}"
chmod 0755 "${RUNNER_DIR}/setup_shared_releases.sh"
chmod 0755 "${RUNNER_DIR}/gonpe-static-publish"
chmod 0755 "${RUNNER_DIR}/gonpe-wp-shared-layout"

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT
curl -fsSLo "${tmp_dir}/wp-cli.phar" \
  https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar
curl -fsSLo "${tmp_dir}/wp-cli.phar.sha512" \
  https://raw.githubusercontent.com/wp-cli/builds/gh-pages/phar/wp-cli.phar.sha512
expected="$(awk 'NR == 1 {print $1}' "${tmp_dir}/wp-cli.phar.sha512")"
actual="$(sha512sum "${tmp_dir}/wp-cli.phar" | awk '{print $1}')"
[[ -n "${expected}" && "${actual}" == "${expected}" ]] || {
  echo "La verificación SHA-512 de WP-CLI falló." >&2
  exit 1
}
php "${tmp_dir}/wp-cli.phar" --info >/dev/null
install -o root -g root -m 0755 "${tmp_dir}/wp-cli.phar" /usr/local/bin/wp

python3 -m venv "${RUNNER_DIR}/.venv"
"${RUNNER_DIR}/.venv/bin/pip" install --disable-pip-version-check -r "${RUNNER_DIR}/requirements.txt"

WP_RELEASES_BASE_DIR=/opt/gonpe/wp-releases \
WP_RUNNER_DIR="${RUNNER_DIR}" \
STATIC_SITE_STAGING_DIR=/opt/gonpe/static-staging \
  bash "${RUNNER_DIR}/setup_shared_releases.sh"

install -d -o root -g root -m 0750 "${ENV_DIR}"
if [[ ! -s "${ENV_FILE}" ]]; then
  token="$(openssl rand -hex 32)"
  printf 'WP_RUNNER_API_TOKEN=%s\nWP_RELEASES_BASE_DIR=/opt/gonpe/wp-releases\n' "${token}" > "${ENV_FILE}"
  unset token
fi
chown root:root "${ENV_FILE}"
chmod 0600 "${ENV_FILE}"

install -o root -g root -m 0644 \
  "${RUNNER_DIR}/gonpe-wp-runner.service" \
  /etc/systemd/system/gonpe-wp-runner.service
systemctl daemon-reload
systemctl enable --now gonpe-wp-runner.service

for attempt in $(seq 1 15); do
  if curl -fsS --max-time 2 http://10.50.0.2:8450/health >/dev/null; then
    break
  fi
  sleep 2
done
curl -fsS --max-time 3 http://10.50.0.2:8450/health
printf '\nWPCLI_RUNNER_READY\n'
printf 'Token almacenado solo en %s (root-only); sincronízalo con WP_RUNNER_API_TOKEN en el backend VPS1.\n' "${ENV_FILE}"
