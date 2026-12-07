#!/usr/bin/env bash
# Create the staging SUPER_ADMIN with a random password stored root-only.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Ejecuta este script con sudo." >&2
  exit 1
fi

EMAIL="admin@gon.pe"
PASSWORD_FILE=/root/gonpe-staging-admin-password

APP_ENV="$(docker exec gonpe_backend python -c 'from app.core.config import settings; print(settings.APP_ENV)')"
if [ "$APP_ENV" != "staging" ]; then
  echo "Entorno no es staging; no se creó ninguna cuenta." >&2
  exit 1
fi

if [ -s "$PASSWORD_FILE" ]; then
  PASSWORD="$(cat "$PASSWORD_FILE")"
else
  PASSWORD="$(openssl rand -hex 24)"
  umask 077
  printf '%s\n' "$PASSWORD" > "$PASSWORD_FILE"
  chmod 600 "$PASSWORD_FILE"
fi

# Idempotently add the default staging plans and create the admin if absent.
docker exec -e SEED_ADMIN_EMAIL="$EMAIL" -e SEED_ADMIN_PASSWORD="$PASSWORD" \
  gonpe_backend python -m app.db.seed

# If the account already existed, rotate its password without changing a
# customer's role or granting privileges to a non-admin account.
docker exec -i -e STAGING_ADMIN_EMAIL="$EMAIL" -e STAGING_ADMIN_PASSWORD="$PASSWORD" \
  gonpe_backend python - <<'PY'
import asyncio
import os
from sqlalchemy import select
from app.core.enums import UserRole
from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.user import User

async def main():
    email = os.environ["STAGING_ADMIN_EMAIL"]
    password = os.environ["STAGING_ADMIN_PASSWORD"]
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            raise SystemExit("Admin seed did not create the requested user")
        if user.role not in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
            raise SystemExit("Existing account is not an administrator; refusing role escalation")
        user.password_hash = hash_password(password)
        user.is_active = True
        user.deleted_at = None
        await session.commit()

asyncio.run(main())
PY

unset PASSWORD
echo "STAGING_ADMIN_READY: $EMAIL"
echo "Contraseña guardada en $PASSWORD_FILE (root-only); no se imprimió."
