#!/usr/bin/env bash
# Encrypted backup for VPS 2 (MariaDB + WordPress sites + Mailu state)
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/gonpe/vps2}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
BACKUP_PASSPHRASE="${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE must be set}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/gonpe_vps2_${TIMESTAMP}.tar.gz.enc"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

# 1. MariaDB all client databases
mysqldump --all-databases --single-transaction --quick > "${TMP_DIR}/mariadb_all.sql"

# 2. Bundle WordPress sites + Mailu data + DB dump with AES-256 encryption
tar -czf - \
  -C "${TMP_DIR}" mariadb_all.sql \
  -C / home \
  -C / mailu opt/gonpe/wp-releases \
  | openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt -pass env:BACKUP_PASSPHRASE -out "${OUT_FILE}"

CHECKSUM="$(sha256sum "${OUT_FILE}" | awk '{print $1}')"
echo "${CHECKSUM}  ${OUT_FILE}" > "${OUT_FILE}.sha256"

find "${BACKUP_DIR}" -type f -name "gonpe_vps2_*" -mtime "+${RETENTION_DAYS}" -delete
echo "Backup VPS 2 completado: ${OUT_FILE} (sha256=${CHECKSUM})"
