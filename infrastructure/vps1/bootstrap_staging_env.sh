#!/usr/bin/env bash
# Generate isolated staging credentials. Run as deployer from repo root.
set -euo pipefail

ENV_FILE="infrastructure/vps1/.env"
if [ -e "$ENV_FILE" ]; then
  echo "Refusing to overwrite existing $ENV_FILE" >&2
  exit 1
fi

DB_PASS="$(openssl rand -hex 32)"
REDIS_PASS="$(openssl rand -hex 32)"
JWT_KEY="$(openssl rand -hex 48)"
FERNET_KEY="$(python3 -c 'import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
umask 077
cat > "$ENV_FILE" <<EOF
APP_ENV=staging
APP_NAME="GON.PE Staging"
BASE_DOMAIN=gon.pe
API_V1_PREFIX=/api/v1
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
POSTGRES_DB=gonpe
POSTGRES_USER=gonpe
POSTGRES_PASSWORD=${DB_PASS}
DATABASE_URL=postgresql+asyncpg://gonpe:${DB_PASS}@postgres:5432/gonpe
REDIS_PASSWORD=${REDIS_PASS}
REDIS_URL=redis://:${REDIS_PASS}@redis:6379/0
JWT_SECRET_KEY=${JWT_KEY}
WIZARD_ENCRYPTION_KEY=${FERNET_KEY}
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7
SUBDOMAIN_RESERVATION_TTL_MINUTES=30
CELERY_AUTO_DISPATCH=false
NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
NEXT_PUBLIC_TURNSTILE_SITE_KEY=1x00000000000000000000AA
TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA
TURNSTILE_EXPECTED_ACTION=
TURNSTILE_EXPECTED_HOSTNAME=
POWERDNS_API_URL=http://vps2-local:8001/api/v1
POWERDNS_API_KEY=local-vps2-secret
POWERDNS_PRIMARY_ZONE=gon.pe.
VPS2_PUBLIC_IPV4=203.0.113.20
CYBERPANEL_API_URL=http://vps2-local:8001
CYBERPANEL_ADMIN_USER=admin
CYBERPANEL_ADMIN_PASS=local-cyberpanel-dev
WP_RUNNER_API_URL=http://vps2-local:8001
WP_RUNNER_API_TOKEN=local-wp-runner-dev
MAILU_API_URL=http://vps2-local:8001/api/v1
MAILU_API_TOKEN=local-mailu-dev
PAY_SOFIA_API_TOKEN=
PAY_SOFIA_WEBHOOK_SECRET=
PAY_SOFIA_ORGANIZATION_REF=GONPE
PAY_SOFIA_PRODUCT_CODE=GON_HOSTING
PAY_SOFIA_RETURN_URL_BASE=http://localhost:3000/payment/result
EOF
chmod 600 "$ENV_FILE"
unset DB_PASS REDIS_PASS JWT_KEY FERNET_KEY
echo "STAGING_ENV_CREATED"
