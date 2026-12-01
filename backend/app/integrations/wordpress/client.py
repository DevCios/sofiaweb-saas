from typing import Any

import httpx

from app.integrations.wordpress.config import WordPressRunnerConfig, get_wordpress_config
from app.integrations.wordpress.exceptions import WordPressProvisionError
from app.modules.wizard.catalog import AUTHORIZED_WP_TEMPLATES

SLUG_TO_WP_THEME = {t["slug"]: t["wp_theme"] for t in AUTHORIZED_WP_TEMPLATES}


class WordPressClient:
    """Declarative WP-CLI orchestration client talking to VPS 2 restricted runner over WireGuard.

    Never executes arbitrary user shell strings; only sends structured JSON payloads
    with allowlisted theme slugs.
    """

    def __init__(
        self,
        config: WordPressRunnerConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_wordpress_config()
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        token = self.config.WP_RUNNER_API_TOKEN.strip()
        if not token:
            raise WordPressProvisionError("WP_RUNNER_API_TOKEN no está configurado.")
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    async def install_wordpress(
        self,
        *,
        domain_name: str,
        system_user: str,
        db_name: str,
        db_user: str,
        db_password: str,
        site_title: str,
        admin_user: str,
        admin_password: str,
        admin_email: str,
    ) -> dict[str, Any]:
        payload = {
            "domain_name": domain_name,
            "system_user": system_user,
            "db_name": db_name,
            "db_user": db_user,
            "db_password": db_password,
            "site_url": f"https://{domain_name}",
            "site_title": site_title,
            "admin_user": admin_user,
            "admin_password": admin_password,
            "admin_email": admin_email,
            "locale": self.config.WP_DEFAULT_LOCALE,
        }
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.WP_RUNNER_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.post("/wp/install", headers=self._headers(), json=payload)
            if resp.status_code not in (200, 201):
                raise WordPressProvisionError(
                    f"WP-CLI install falló para {domain_name}: HTTP {resp.status_code}"
                )
            return resp.json()

    async def configure_wordpress(
        self,
        *,
        domain_name: str,
        system_user: str,
        template_slug: str,
        business_name: str,
        description: str,
        smtp_user: str | None = None,
        smtp_password: str | None = None,
    ) -> dict[str, Any]:
        wp_theme = SLUG_TO_WP_THEME.get(template_slug)
        if not wp_theme:
            raise WordPressProvisionError(
                f"Plantilla '{template_slug}' no autorizada para instalación."
            )
        payload = {
            "domain_name": domain_name,
            "system_user": system_user,
            "theme": wp_theme,
            "timezone": self.config.WP_DEFAULT_TIMEZONE,
            "permalink_structure": "/%postname%/",
            "business_name": business_name,
            "blogdescription": description,
            "smtp": {
                "host": self.config.WP_SMTP_HOST,
                "port": self.config.WP_SMTP_PORT,
                "encryption": "tls",
                "username": smtp_user,
                "password": smtp_password,
            }
            if smtp_user
            else None,
        }
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.WP_RUNNER_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.post("/wp/configure", headers=self._headers(), json=payload)
            if resp.status_code != 200:
                raise WordPressProvisionError(
                    f"WP-CLI configure falló para {domain_name}: HTTP {resp.status_code}"
                )
            return resp.json()

    async def verify_web_access(self, *, domain_name: str) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=20.0,
            transport=self._transport,
        ) as client:
            resp = await client.post(
                "/wp/verify",
                headers=self._headers(),
                json={"domain_name": domain_name, "expected_https": True},
            )
            if resp.status_code != 200:
                raise WordPressProvisionError(
                    f"Verificación web falló para {domain_name}: HTTP {resp.status_code}"
                )
            data = resp.json()
            if not data.get("ok"):
                raise WordPressProvisionError(
                    f"Sitio {domain_name} no pasó verificación HTTP/HTTPS: {data.get('detail')}"
                )
            return data
