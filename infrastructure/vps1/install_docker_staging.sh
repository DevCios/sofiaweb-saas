#!/usr/bin/env bash
# Install Ubuntu Docker packages and start the loopback-only staging stack.
# Run with sudo after the source and staging environment have been prepared.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y docker.io docker-compose-v2
systemctl enable --now docker

bash "$ROOT/infrastructure/vps1/deploy_staging.sh"
