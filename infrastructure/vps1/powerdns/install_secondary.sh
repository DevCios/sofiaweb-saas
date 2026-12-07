#!/usr/bin/env bash
# Install a PowerDNS Authoritative secondary on VPS1 for staging.
# Run as root. This script refuses to replace an existing non-empty database.
set -euo pipefail

PRIMARY_IPV4="${PRIMARY_IPV4:-172.233.217.253}"
SECONDARY_PUBLIC_IPV4="${SECONDARY_PUBLIC_IPV4:-172.234.207.92}"
SECONDARY_WG_IPV4="${SECONDARY_WG_IPV4:-10.50.0.1}"
ZONE="gon.pe"
DB=/var/lib/powerdns/pdns.sqlite3
CONF=/etc/powerdns/pdns.d/gonpe-secondary.conf

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y pdns-server pdns-backend-sqlite3 dnsutils sqlite3
systemctl stop pdns || true

install -d -o pdns -g pdns -m 0750 /var/lib/powerdns
if [ ! -e "$DB" ] || ! sqlite3 "$DB" "SELECT 1 FROM sqlite_master WHERE type='table' AND name='domains';" | grep -q 1; then
  if [ -e "$DB" ] && [ -s "$DB" ]; then
    cp -an "$DB" "${DB}.pre-gonpe-backup"
  fi
  sqlite3 "$DB" < /usr/share/doc/pdns-backend-sqlite3/schema.sqlite3.sql
fi
chown pdns:pdns "$DB"
chmod 0640 "$DB"

# Ubuntu enables BIND by default. Preserve it outside include-dir entirely;
# its bind-* settings are unknown when only the SQLite module is loaded.
BIND_CONF=/etc/powerdns/pdns.d/bind.conf
if [ -f "$BIND_CONF" ]; then
  if [ ! -e /etc/powerdns/pdns.d/bind.conf.gonpe-backup ]; then
    cp -p "$BIND_CONF" /etc/powerdns/pdns.d/bind.conf.gonpe-backup
  fi
  mv -f "$BIND_CONF" /etc/powerdns/pdns.d/bind.conf.gonpe-disabled
fi

cat > "$CONF" <<EOF
# GON.PE staging authoritative secondary; AXFR master is VPS2.
launch=gsqlite3
gsqlite3-database=${DB}
secondary=yes
primary=no
# systemd-resolved owns 127.0.0.53:53; do not bind wildcard 0.0.0.0.
local-address=${SECONDARY_PUBLIC_IPV4},${SECONDARY_WG_IPV4}
allow-notify-from=${PRIMARY_IPV4}
disable-axfr=yes
api=no
webserver=no
version-string=anonymous
EOF
chown root:pdns "$CONF"
chmod 0640 "$CONF"

ufw allow 53/tcp comment "Authoritative DNS TCP"
ufw allow 53/udp comment "Authoritative DNS UDP"
ufw reload

systemctl enable pdns
systemctl restart pdns
if ! sqlite3 "$DB" "SELECT name FROM domains WHERE lower(name)=lower('$ZONE');" | grep -Fxq "$ZONE"; then
  pdnsutil create-secondary-zone "$ZONE" "$PRIMARY_IPV4"
fi
pdns_control retrieve "$ZONE"

for _ in $(seq 1 30); do
  if dig +short SOA "@${SECONDARY_WG_IPV4}" "$ZONE" | grep -q 'ns1.gon.pe'; then
    break
  fi
  sleep 2
done
dig +short SOA "@${SECONDARY_WG_IPV4}" "$ZONE" | grep -q 'ns1.gon.pe' || {
  echo "AXFR solicitada pero la zona aún no responde por wg0; revisar sudo journalctl -u pdns -n 50." >&2
  exit 1
}

pdnsutil check-zone "$ZONE"
echo "STAGING_SECONDARY_CONFIGURED"
