#!/usr/bin/env bash
# Lightweight telemetry heartbeat agent (runs via cron every 5 min over HTTPS)
set -euo pipefail

SERVER_CODE="${SERVER_CODE:?Set SERVER_CODE (VPS1_APP or VPS2_HOSTING)}"
API_URL="${GONPE_API_URL:-https://gon.pe/api/v1}"
HEARTBEAT_TOKEN="${GONPE_HEARTBEAT_TOKEN:?Set GONPE_HEARTBEAT_TOKEN}"
PUBLIC_IPV4="${GONPE_PUBLIC_IPV4:-}"
MAIL_OUTBOUND_IPV4="${GONPE_MAIL_OUTBOUND_IPV4:-}"

CPU_PCT="$(top -bn1 | awk '/Cpu\(s\)/ {print 100 - $8}')"
RAM_PCT="$(free | awk '/Mem:/ {printf "%.1f", $3/$2 * 100.0}')"
DISK_PCT="$(df -P / | awk 'NR==2 {gsub("%",""); print $5}')"
MAIL_QUEUE=0
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -q 'mailu-smtp'; then
  MAIL_QUEUE="$(docker exec mailu-smtp postqueue -p 2>/dev/null | grep -c '^[A-F0-9]' || true)"
fi

PAYLOAD="{\"cpu_pct\": ${CPU_PCT:-0}, \"ram_pct\": ${RAM_PCT:-0}, \"disk_pct\": ${DISK_PCT:-0}, \"mail_queue_depth\": ${MAIL_QUEUE:-0},"
if [[ -n "$PUBLIC_IPV4" ]]; then
  PAYLOAD="${PAYLOAD}\"public_ipv4\": \"${PUBLIC_IPV4}\","
fi
if [[ -n "$MAIL_OUTBOUND_IPV4" ]]; then
  PAYLOAD="${PAYLOAD}\"mail_outbound_ipv4\": \"${MAIL_OUTBOUND_IPV4}\","
fi
PAYLOAD="${PAYLOAD%,}}"

curl -fsS -X POST "${API_URL}/admin/servers/${SERVER_CODE}/heartbeat/agent" \
  -H "X-GONPE-Heartbeat-Token: ${HEARTBEAT_TOKEN}" \
  -H "Content-Type: application/json" \
  -d "$PAYLOAD" \
  >/dev/null
