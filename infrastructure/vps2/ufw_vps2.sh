#!/usr/bin/env bash
# Hardened UFW firewall rules for VPS 2 (Hosting, Mailu & PowerDNS)
set -euo pipefail

ADMIN_SSH_CIDR="${ADMIN_SSH_CIDR:?Set ADMIN_SSH_CIDR (e.g. 203.0.113.10/32)}"
SECONDARY_DNS_IP="${SECONDARY_DNS_IP:?Set SECONDARY_DNS_IP for AXFR}"

ufw default deny incoming
ufw default allow outgoing

# Admin SSH
ufw allow from "${ADMIN_SSH_CIDR}" to any port 22 proto tcp comment "Admin SSH"

# Public Web (OpenLiteSpeed exclusively owns 80/443)
ufw allow 80/tcp comment "HTTP OpenLiteSpeed"
ufw allow 443/tcp comment "HTTPS OpenLiteSpeed"

# Public Authoritative DNS (PowerDNS)
ufw allow 53/tcp comment "DNS TCP"
ufw allow 53/udp comment "DNS UDP"

# Public Mail (Mailu exclusively owns 25/465/587/993 — CyberPanel Postfix/Dovecot MUST be disabled)
ufw allow 25/tcp comment "SMTP Inbound"
ufw allow 465/tcp comment "SMTPS"
ufw allow 587/tcp comment "SMTP Submission STARTTLS"
ufw allow 993/tcp comment "IMAPS TLS"

# WireGuard private tunnel
ufw allow 51820/udp comment "WireGuard Tunnel"

# Administrative APIs STRICTLY restricted to VPS 1 over WireGuard wg0 (10.50.0.1)
ufw allow in on wg0 from 10.50.0.1 to any port 8090 proto tcp comment "CyberPanel API (VPS1 only)"
ufw allow in on wg0 from 10.50.0.1 to any port 8081 proto tcp comment "PowerDNS API (VPS1 only)"
ufw allow in on wg0 from 10.50.0.1 to any port 8444 proto tcp comment "Mailu Admin API (VPS1 only)"
ufw allow in on wg0 from 10.50.0.1 to any port 8450 proto tcp comment "WP-CLI Runner (VPS1 only)"

# Allow AXFR from external Secondary DNS
ufw allow from "${SECONDARY_DNS_IP}" to any port 53 proto tcp comment "Secondary DNS AXFR"

ufw --force enable

# CyberPanel may leave firewalld active with broad public rules (including
# panel and mail ports). UFW is the single firewall policy for this host.
if systemctl cat firewalld.service >/dev/null 2>&1; then
  systemctl disable --now firewalld.service
  ufw reload
fi

ufw status verbose
