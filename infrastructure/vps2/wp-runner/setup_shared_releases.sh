#!/usr/bin/env bash
# Bootstrap idempotente del árbol compartido de WordPress Core y Plugins Base (ADR-009) en VPS 2.
# Ejecutar como root en VPS 2 después de copiar infrastructure/vps2/wp-runner/ en /opt/gonpe-wp-runner.
set -euo pipefail

RELEASES_ROOT="${WP_RELEASES_BASE_DIR:-/opt/gonpe/wp-releases}"
RUNNER_DIR="${WP_RUNNER_DIR:-/opt/gonpe-wp-runner}"
RUNNER_USER="gonpe-runner"
RELEASE_USER="gonpe_rel"
RELEASE_HOME="/var/lib/gonpe-rel"
SUDOERS_FILE="/etc/sudoers.d/gonpe-wp-runner"
MOUNT_HELPER="${RUNNER_DIR}/gonpe-wp-shared-mounts"
MOUNT_UNIT="${RUNNER_DIR}/gonpe-wp-shared-mounts.service"

echo "[1/6] Creando usuarios del sistema (${RUNNER_USER} y ${RELEASE_USER}) si no existen..."
id -u "${RUNNER_USER}" >/dev/null 2>&1 || useradd --system --home-dir /nonexistent --shell /usr/sbin/nologin "${RUNNER_USER}"
id -u "${RELEASE_USER}" >/dev/null 2>&1 || useradd --system --home-dir "${RELEASE_HOME}" --shell /usr/sbin/nologin "${RELEASE_USER}"
usermod --home "${RELEASE_HOME}" "${RELEASE_USER}"
install -d -o "${RELEASE_USER}" -g "${RELEASE_USER}" -m 0750 "${RELEASE_HOME}"

echo "[2/6] Creando estructura de directorios en ${RELEASES_ROOT}..."
mkdir -p \
  "${RELEASES_ROOT}/core/channels" \
  "${RELEASES_ROOT}/plugins" \
  "${RELEASES_ROOT}/mu-plugins/channels/canary" \
  "${RELEASES_ROOT}/mu-plugins/channels/stable"

STATIC_STAGING_ROOT="${STATIC_SITE_STAGING_DIR:-/opt/gonpe/static-staging}"
mkdir -p "${STATIC_STAGING_ROOT}"
chown "${RUNNER_USER}:${RUNNER_USER}" "${STATIC_STAGING_ROOT}"
chmod 0750 "${STATIC_STAGING_ROOT}"
install -o root -g root -m 0755 "${RUNNER_DIR}/gonpe-static-publish" /usr/local/bin/gonpe-static-publish
install -o root -g root -m 0755 "${RUNNER_DIR}/gonpe-wp-shared-layout" /usr/local/bin/gonpe-wp-shared-layout

# Ensure new release directories inherit the release group.
usermod -a -G "${RELEASE_USER}" "${RUNNER_USER}"

echo "[3/6] Instalando mu-plugin gonpe-guard.php en canales canary y stable..."
GUARD_SRC="${RUNNER_DIR}/mu-plugins/gonpe-guard.php"
if [[ ! -f "${GUARD_SRC}" ]]; then
  echo "ERROR: No se encontró ${GUARD_SRC}. Copia primero infrastructure/vps2/wp-runner/ en ${RUNNER_DIR}." >&2
  exit 1
fi
cp -f "${GUARD_SRC}" "${RELEASES_ROOT}/mu-plugins/channels/canary/gonpe-guard.php"
cp -f "${GUARD_SRC}" "${RELEASES_ROOT}/mu-plugins/channels/stable/gonpe-guard.php"

if [[ ! -f "${RELEASES_ROOT}/managed-plugins.json" ]]; then
  printf '{\n  "plugins": {}\n}\n' > "${RELEASES_ROOT}/managed-plugins.json"
fi

echo "[4/6] Aplicando permisos read-only para tenants (755/644, dueño ${RUNNER_USER}:${RELEASE_USER})..."
chown -R "${RUNNER_USER}:${RELEASE_USER}" "${RELEASES_ROOT}"
find "${RELEASES_ROOT}" -type d -exec chmod 2775 {} +
find "${RELEASES_ROOT}" -type f -exec chmod 644 {} +

echo "[5/6] Configurando sudoers restringido a comandos permitidos..."
cat > "${SUDOERS_FILE}" <<EOF
# GON.PE WP-CLI Runner: permite ejecutar únicamente WP-CLI sin shell arbitrario
Defaults:${RUNNER_USER} !requiretty
${RUNNER_USER} ALL=(ALL) NOPASSWD: /usr/local/bin/wp *
${RUNNER_USER} ALL=(root) NOPASSWD: /usr/local/bin/gonpe-static-publish *
${RUNNER_USER} ALL=(root) NOPASSWD: /usr/local/bin/gonpe-wp-shared-layout *
EOF
chmod 440 "${SUDOERS_FILE}"
visudo -cf "${SUDOERS_FILE}"

echo "[6/6] Instalando restauración de montajes compartidos al arrancar..."
if [[ ! -f "${MOUNT_HELPER}" || ! -f "${MOUNT_UNIT}" ]]; then
  echo "ERROR: faltan ${MOUNT_HELPER} o ${MOUNT_UNIT}. Copia la versión actualizada del runner." >&2
  exit 1
fi
install -o root -g root -m 0755 "${MOUNT_HELPER}" /usr/local/sbin/gonpe-wp-shared-mounts
install -o root -g root -m 0644 "${MOUNT_UNIT}" /etc/systemd/system/gonpe-wp-shared-mounts.service
systemctl daemon-reload
systemctl enable --now gonpe-wp-shared-mounts.service

echo ""
echo "Bootstrap de WordPress compartido completado."
echo "Reinicia el runner para aplicar el grupo suplementario: systemctl restart gonpe-wp-runner"
echo "Siguiente paso en OpenLiteSpeed / PHP:"
echo "  - Incluir '${RELEASES_ROOT}' en open_basedir para que los tenants lean el Core y plugins base."
echo "  - Instalar / habilitar gonpe-wp-runner.service y promover la primera versión de Core y plugins base desde /admin."
