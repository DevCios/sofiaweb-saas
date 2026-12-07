#!/usr/bin/env bash
# Hardened UFW firewall rules for VPS 1 (Application Server)
set -euo pipefail

ADMIN_SSH_CIDR="${ADMIN_SSH_CIDR:?Set ADMIN_SSH_CIDR (e.g. 203.0.113.10/32)}"

ufw default deny incoming
ufw default allow outgoing

# Restricted admin SSH
ufw allow from "${ADMIN_SSH_CIDR}" to any port 22 proto tcp comment "Admin SSH"

# Public HTTPS/HTTP (NGINX)
ufw allow 80/tcp comment "HTTP ACME/Redirect"
ufw allow 443/tcp comment "HTTPS GON.PE"

# Public authoritative DNS (PowerDNS secondary for gon.pe)
ufw allow 53/tcp comment "Authoritative DNS TCP"
ufw allow 53/udp comment "Authoritative DNS UDP"

# WireGuard private tunnel with VPS 2
ufw allow 51820/udp comment "WireGuard Tunnel"

# PostgreSQL (5432) and Redis (6379) remain strictly internal inside Docker network
ufw --force enable
ufw status verbose
