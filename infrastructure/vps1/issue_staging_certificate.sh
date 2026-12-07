#!/usr/bin/env bash
# Issue a Let's Encrypt certificate after public A records point to VPS1.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run as root." >&2; exit 1; }
VPS1_IPV4="${VPS1_IPV4:-172.234.207.92}"
CERTBOT_EMAIL="${CERTBOT_EMAIL:-}"

command -v dig >/dev/null || { apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y dnsutils; }
command -v certbot >/dev/null || { apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y certbot; }

for host in gon.pe www.gon.pe; do
  answers="$(dig +short @1.1.1.1 A "$host" | sort -u)"
  if [ "$answers" != "$VPS1_IPV4" ]; then
    echo "$host must resolve only to $VPS1_IPV4; current A answers: ${answers:-none}" >&2
    exit 1
  fi
  aaaa="$(dig +short @1.1.1.1 AAAA "$host" | sort -u)"
  if [ -n "$aaaa" ]; then
    echo "$host has AAAA records but IPv6 is not configured for this staging edge: $aaaa" >&2
    exit 1
  fi
done

if ss -ltnH 'sport = :80' | grep -q .; then
  echo "Port 80 is already in use; stop the listener before standalone validation." >&2
  exit 1
fi

if [ -z "$CERTBOT_EMAIL" ]; then
  read -r -p "Email for Let's Encrypt renewal notices: " CERTBOT_EMAIL
fi
[[ "$CERTBOT_EMAIL" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] || {
  echo "A valid email address is required for certificate renewal notices." >&2
  exit 1
}

certbot certonly --standalone --non-interactive --agree-tos \
  --email "$CERTBOT_EMAIL" -d gon.pe -d www.gon.pe

install -d -m 0755 /etc/letsencrypt/renewal-hooks/pre /etc/letsencrypt/renewal-hooks/post
cat > /etc/letsencrypt/renewal-hooks/pre/stop-gonpe-staging-proxy <<'EOF'
#!/bin/sh
docker stop gonpe_staging_public_proxy >/dev/null 2>&1 || true
EOF
cat > /etc/letsencrypt/renewal-hooks/post/start-gonpe-staging-proxy <<'EOF'
#!/bin/sh
docker start gonpe_staging_public_proxy >/dev/null 2>&1 || true
EOF
chmod 0755 /etc/letsencrypt/renewal-hooks/pre/stop-gonpe-staging-proxy \
  /etc/letsencrypt/renewal-hooks/post/start-gonpe-staging-proxy
systemctl enable --now certbot.timer
echo "STAGING_CERTIFICATE_READY: gon.pe, www.gon.pe"
