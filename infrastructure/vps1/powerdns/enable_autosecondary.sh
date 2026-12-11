#!/usr/bin/env bash
# Let the VPS1 PowerDNS secondary pick up customer domain zones (minegocio.com)
# automatically when VPS2 creates them and sends NOTIFY. Only needed with
# DNS_PROVIDER=powerdns (staging); with Linode, Linode serves every zone.
# Run as root after install_secondary.sh. Safe to run again.
set -euo pipefail

PRIMARY_IPV4="${PRIMARY_IPV4:-172.233.217.253}"
# NS name customer zones list for this server (see PLATFORM_NAMESERVERS).
SECONDARY_NS_NAME="${SECONDARY_NS_NAME:-ns2.gon.pe}"
CONF=/etc/powerdns/pdns.d/gonpe-autosecondary.conf

cat > "$CONF" <<EOF
# Create secondary zones on NOTIFY from the autoprimary below (customer domains).
autosecondary=yes
EOF
chown root:pdns "$CONF"
chmod 0640 "$CONF"

if ! pdnsutil list-autoprimaries 2>/dev/null | grep -q "^${PRIMARY_IPV4}[[:space:]]"; then
  pdnsutil add-autoprimary "$PRIMARY_IPV4" "$SECONDARY_NS_NAME"
fi

systemctl restart pdns
pdnsutil list-autoprimaries
echo "AUTOSECONDARY_CONFIGURED"
