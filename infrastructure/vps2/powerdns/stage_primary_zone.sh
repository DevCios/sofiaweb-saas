#!/usr/bin/env bash
# Configure the gon.pe staging zone on VPS2. Run as root after reviewing IPs.
set -euo pipefail

VPS1_IPV4="${VPS1_IPV4:-172.234.207.92}"
VPS2_IPV4="${VPS2_IPV4:-172.233.217.253}"
ZONE="gon.pe"

systemctl is-active --quiet pdns
pdnsutil zone check "$ZONE" >/dev/null

CONF=/etc/powerdns/pdns.d/gonpe-replication.conf
install -m 0640 -o root -g pdns /dev/null "$CONF"
cat > "$CONF" <<EOF
# Staging primary/secondary transfer settings. AXFR is restricted to VPS1.
primary=yes
allow-axfr-ips=127.0.0.1,${VPS1_IPV4}
also-notify=${VPS1_IPV4}
disable-axfr=no
EOF
chown root:pdns "$CONF"
chmod 0640 "$CONF"

# Replace the placeholder SOA and ensure this zone has both nameservers.
pdnsutil rrset replace "$ZONE" "$ZONE" SOA 300 \
  "ns1.gon.pe. hostmaster.gon.pe. 2026120701 3600 1800 1209600 300"
pdnsutil rrset replace "$ZONE" "$ZONE" NS 300 \
  "ns1.gon.pe." "ns2.gon.pe."

# Staging web, DNS and mail host records. Mail delivery to the public internet
# remains pending provider port-25 approval and public Mailu exposure.
pdnsutil rrset replace "$ZONE" "$ZONE" A 300 "$VPS1_IPV4"
pdnsutil rrset replace "$ZONE" "www.$ZONE" A 300 "$VPS1_IPV4"
pdnsutil rrset replace "$ZONE" "ns1.$ZONE" A 300 "$VPS2_IPV4"
pdnsutil rrset replace "$ZONE" "ns2.$ZONE" A 300 "$VPS1_IPV4"
pdnsutil rrset replace "$ZONE" "mail.$ZONE" A 300 "$VPS2_IPV4"
pdnsutil rrset replace "$ZONE" "$ZONE" MX 300 "10 mail.$ZONE."
pdnsutil rrset replace "$ZONE" "$ZONE" TXT 300 '"v=spf1 mx ip4:172.233.217.253 ~all"'
pdnsutil rrset replace "$ZONE" "_dmarc.$ZONE" TXT 300 '"v=DMARC1; p=none; rua=mailto:postmaster@gon.pe"'

pdnsutil zone check "$ZONE"
systemctl restart pdns
pdns_control notify "$ZONE"
echo "STAGING_PRIMARY_CONFIGURED"
