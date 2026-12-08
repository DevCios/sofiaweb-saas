from typing import Any

import httpx

from app.integrations.wordpress.config import WordPressRunnerConfig, get_wordpress_config
from app.integrations.wordpress.exceptions import WordPressProvisionError
from app.modules.wizard.catalog import AUTHORIZED_WP_TEMPLATES

SLUG_TO_WP_THEME = {t["slug"]: t["wp_theme"] for t in AUTHORIZED_WP_TEMPLATES}


class WordPressClient:
    """Declarative WP-CLI orchestration client talking to VPS 2 restricted runner over WireGuard.

    Never executes arbitrary user shell strings; only sends structured JSON payloads
    with allowlisted theme slugs and strictly validated release identifiers.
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

    async def _post(self, path: str, payload: dict[str, Any], *, timeout: float | None = None) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=timeout or self.config.WP_RUNNER_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.post(path, headers=self._headers(), json=payload)
            if resp.status_code not in (200, 201):
                try:
                    error_body = resp.json()
                except ValueError:
                    error_body = None
                detail = error_body.get("detail") if isinstance(error_body, dict) else None
                if not isinstance(detail, str) or not detail.strip():
                    detail = resp.text
                detail = " ".join(detail.split())[:300] or "sin detalle"
                raise WordPressProvisionError(
                    f"WP-CLI runner falló en {path}: HTTP {resp.status_code}: {detail}"
                )
            return resp.json()

    async def stage_static_site(self, *, order_id: str, filename: str, archive: bytes) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=120.0,
            transport=self._transport,
        ) as client:
            resp = await client.post(
                f"/static/stage/{order_id}",
                headers={"Authorization": f"Bearer {self.config.WP_RUNNER_API_TOKEN.strip()}"},
                files={"archive": (filename, archive, "application/zip")},
            )
            if resp.status_code not in (200, 201):
                raise WordPressProvisionError(f"VPS2 rechazó el ZIP ({resp.status_code}): {resp.text[:250]}")
            return resp.json()

    async def publish_static_site(self, *, order_id: str, domain_name: str, system_user: str) -> dict[str, Any]:
        return await self._post(
            "/static/publish",
            {"order_id": order_id, "domain_name": domain_name, "system_user": system_user},
            timeout=120.0,
        )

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
        use_shared_core: bool = True,
        release_channel: str = "stable",
        base_plugins: list[str] | None = None,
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
            "use_shared_core": use_shared_core,
            "release_channel": release_channel,
            "base_plugins": base_plugins or [],
        }
        return await self._post("/wp/install", payload, timeout=300.0)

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
        return await self._post("/wp/configure", payload, timeout=300.0)

    async def verify_web_access(
        self,
        *,
        domain_name: str,
        system_user: str,
        check_wp_db: bool = True,
    ) -> dict[str, Any]:
        data = await self._post(
            "/wp/verify",
            {
                "domain_name": domain_name,
                "system_user": system_user,
                "expected_https": True,
                "check_wp_db": check_wp_db,
            },
            timeout=20.0,
        )
        if not data.get("ok"):
            raise WordPressProvisionError(
                f"Sitio {domain_name} no pasó verificación HTTP/HTTPS: {data.get('detail')}"
            )
        return data

    # --- ADR-009: Shared Core & Base Plugin Release Operations ---

    async def get_releases_status(self) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=15.0,
            transport=self._transport,
        ) as client:
            resp = await client.get("/wp/releases/status", headers=self._headers())
            if resp.status_code != 200:
                raise WordPressProvisionError(
                    f"WP-CLI runner falló en /wp/releases/status: HTTP {resp.status_code}"
                )
            return resp.json()

    async def stage_core_release(self, *, version: str, locale: str | None = None) -> dict[str, Any]:
        return await self._post(
            "/wp/releases/core/stage",
            {"version": version, "locale": locale or self.config.WP_DEFAULT_LOCALE},
        )

    async def promote_core_release(self, *, version: str, channel: str) -> dict[str, Any]:
        return await self._post(
            "/wp/releases/core/promote",
            {"version": version, "channel": channel},
        )

    async def stage_plugin_release(self, *, slug: str, version: str) -> dict[str, Any]:
        return await self._post(
            "/wp/releases/plugins/stage",
            {"slug": slug, "version": version},
        )

    async def promote_plugin_release(self, *, slug: str, version: str, channel: str) -> dict[str, Any]:
        return await self._post(
            "/wp/releases/plugins/promote",
            {"slug": slug, "version": version, "channel": channel},
        )

    async def sync_tenant_release(
        self,
        *,
        domain_name: str,
        system_user: str,
        channel: str,
        base_plugins: list[str],
        activate_plugins: list[str] | None = None,
        run_db_upgrade: bool = True,
    ) -> dict[str, Any]:
        return await self._post(
            "/wp/tenants/sync",
            {
                "domain_name": domain_name,
                "system_user": system_user,
                "channel": channel,
                "base_plugins": base_plugins,
                "activate_plugins": activate_plugins or [],
                "run_db_upgrade": run_db_upgrade,
            },
        )

    async def upgrade_tenant_db(
        self,
        *,
        domain_name: str,
        system_user: str,
        flush_cache: bool = True,
    ) -> dict[str, Any]:
        return await self._post(
            "/wp/tenants/upgrade-db",
            {
                "domain_name": domain_name,
                "system_user": system_user,
                "flush_cache": flush_cache,
            },
        )
