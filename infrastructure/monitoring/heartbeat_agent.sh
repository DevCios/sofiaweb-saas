#!/usr/bin/env bash
# Lightweight telemetry heartbeat agent (runs via cron every 5 min over WireGuard)
set -euo pipefail

SERVER_CODE="${SERVER_CODE:?Set SERVER_CODE (VPS1_APP or VPS2_HOSTING)}"
API_URL="${GONPE_INTERNAL_API_URL:-http://10.50.0.1:8000/api/v1}"
ADMIN_JWT="${GONPE_HEARTBEAT_TOKEN:?Set GONPE_HEARTBEAT_TOKEN}"

CPU_PCT="$(top -bn1 | awk '/Cpu\(s\)/ {print 100 - $8}')"
RAM_PCT="$(free | awk '/Mem:/ {printf "%.1f", $3/$2 * 100.0}')"
DISK_PCT="$(df -P / | awk 'NR==2 {gsub("%",""); print $5}')"
MAIL_QUEUE=0
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -q 'mailu-smtp'; then
  MAIL_QUEUE="$(docker exec mailu-smtp postqueue -p 2>/dev/null | grep -c '^[A-F0-9]' || true)"
fi

curl -fsS -X POST "${API_URL}/admin/servers/${SERVER_CODE}/heartbeat" \
  -H "Authorization: Bearer ${ADMIN_JWT}" \
  -H "Content-Type: application/json" \
  -d "{\"cpu_pct\": ${CPU_PCT:-0}, \"ram_pct\": ${RAM_PCT:-0}, \"disk_pct\": ${DISK_PCT:-0}, \"mail_queue_depth\": ${MAIL_QUEUE:-0}}" \
  >/dev/null
