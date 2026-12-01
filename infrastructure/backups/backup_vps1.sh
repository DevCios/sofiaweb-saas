#!/usr/bin/env bash
# Encrypted PostgreSQL backup for VPS 1 (GON.PE Control Plane)
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/gonpe/vps1}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"
BACKUP_PASSPHRASE="${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE must be set}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/gonpe_pg_${TIMESTAMP}.sql.gz.enc"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

docker exec gonpe_postgres pg_dump -U "${POSTGRES_USER:-gonpe}" "${POSTGRES_DB:-gonpe}" \
  | gzip -9 \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt -pass env:BACKUP_PASSPHRASE -out "${OUT_FILE}"

CHECKSUM="$(sha256sum "${OUT_FILE}" | awk '{print $1}')"
SIZE_BYTES="$(stat -c%s "${OUT_FILE}")"
echo "${CHECKSUM}  ${OUT_FILE}" > "${OUT_FILE}.sha256"

# Prune backups older than retention window
find "${BACKUP_DIR}" -type f -name "gonpe_pg_*" -mtime "+${RETENTION_DAYS}" -delete

echo "Backup VPS 1 completado: ${OUT_FILE} (${SIZE_BYTES} bytes, sha256=${CHECKSUM})"
