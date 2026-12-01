#!/usr/bin/env bash
# Pre-flight validation for VPS 2 BEFORE installing Mailu / PowerDNS / CyberPanel
set -euo pipefail

echo "=== GON.PE VPS 2 PRE-FLIGHT CHECK ==="

PUBLIC_IP="$(curl -4 -fsS https://ifconfig.me || hostname -I | awk '{print $1}')"
echo "[1/4] IP pública detectada: ${PUBLIC_IP}"

echo "[2/4] Verificando PTR / rDNS..."
PTR="$(dig +short -x "${PUBLIC_IP}" || true)"
if [[ -z "${PTR}" ]]; then
  echo "  [WARN] Sin PTR/rDNS configurado. Configurar PTR -> mail.gon.pe antes de enviar correos."
else
  echo "  [OK] PTR actual: ${PTR}"
fi

echo "[3/4] Verificando disponibilidad de puerto SMTP 25 saliente (timeout 5s)..."
if timeout 5 bash -c "</dev/tcp/gmail-smtp-in.l.google.com/25" 2>/dev/null; then
  echo "  [OK] Puerto 25 saliente ABIERTO."
else
  echo "  [CRITICAL] Puerto 25 saliente BLOQUEADO por el proveedor VPS. Solicitar desbloqueo o cambiar proveedor."
fi

echo "[4/4] Verificando reputación previa en listas negras DNSBL..."
REV_IP="$(echo "${PUBLIC_IP}" | awk -F. '{print $4"."$3"."$2"."$1}')"
for ZONE in zen.spamhaus.org b.barracudacentral.org bl.spamcop.net dnsbl.sorbs.net; do
  RES="$(dig +short "${REV_IP}.${ZONE}" || true)"
  if [[ -n "${RES}" ]]; then
    echo "  [CRITICAL] IP LISTADA en ${ZONE} (${RES})"
  else
    echo "  [OK] Limpia en ${ZONE}"
  fi
done

echo "=== Puertos actualmente en escucha (revisar conflictos 25/53/80/443/587/993) ==="
ss -tulnp | grep -E ':(25|53|80|443|465|587|993)\b' || echo "  Sin colisiones activas."
