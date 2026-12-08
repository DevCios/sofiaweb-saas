import asyncio
from typing import Any

import httpx

from app.integrations.cyberpanel.config import CyberPanelConfig, get_cyberpanel_config
from app.integrations.cyberpanel.exceptions import CyberPanelAPIError, CyberPanelConfigError


class CyberPanelClient:
    """CyberPanel REST API client (restricted to VPS 1 -> VPS 2 WireGuard tunnel)."""

    def __init__(
        self,
        config: CyberPanelConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_cyberpanel_config()
        self._transport = transport

    def _auth_fields(self) -> dict[str, str]:
        if not self.config.CYBERPANEL_ADMIN_PASS.strip():
            raise CyberPanelConfigError("CYBERPANEL_ADMIN_PASS no está configurada.")
        return {
            "adminUser": self.config.CYBERPANEL_ADMIN_USER,
            "adminPass": self.config.CYBERPANEL_ADMIN_PASS,
        }

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {**self._auth_fields(), **payload}
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.CYBERPANEL_TIMEOUT_SECONDS,
            verify=self.config.CYBERPANEL_VERIFY_TLS,
            transport=self._transport,
        ) as client:
            resp = await client.post(path, json=body)
            if resp.status_code != 200:
                raise CyberPanelAPIError(f"CyberPanel HTTP {resp.status_code} en {path}")
            data = resp.json()
            return data if isinstance(data, dict) else {"raw": data}

    async def _cloud_post(self, controller: str, payload: dict[str, Any]) -> dict[str, Any]:
        token = self.config.CYBERPANEL_API_TOKEN.strip()
        if not token:
            raise CyberPanelConfigError("CYBERPANEL_API_TOKEN no está configurado.")
        # CyberPanel stores some API keys with the "Basic " scheme already included.
        # Normalize it here so the outgoing header never becomes "Basic Basic ...".
        for prefix in ("Basic ", "Bearer "):
            if token.startswith(prefix):
                token = token[len(prefix):].strip()
                break
        body = {
            **payload,
            "serverUserName": self.config.CYBERPANEL_ADMIN_USER,
            "controller": controller,
        }
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.CYBERPANEL_TIMEOUT_SECONDS,
            verify=self.config.CYBERPANEL_VERIFY_TLS,
            transport=self._transport,
        ) as client:
            resp = await client.post(
                "/cloudAPI/",
                json=body,
                headers={"Authorization": f"Basic {token}"},
            )
            if resp.status_code != 200:
                raise CyberPanelAPIError(f"CyberPanel HTTP {resp.status_code} en /cloudAPI/ ({controller})")
            data = resp.json()
            return data if isinstance(data, dict) else {"raw": data}

    async def create_website(
        self,
        *,
        domain_name: str,
        owner_email: str,
        website_owner: str,
        owner_password: str,
        package_name: str | None = None,
    ) -> dict[str, Any]:
        php_version = self.config.CYBERPANEL_PHP_VERSION
        data = await self._post(
            "/api/createWebsite",
            {
                "domainName": domain_name,
                "ownerEmail": owner_email,
                "packageName": package_name or self.config.CYBERPANEL_DEFAULT_PACKAGE,
                "websiteOwner": website_owner,
                "ownerPassword": owner_password,
                "websitesLimit": 1,
                "acl": "user",
                "php": php_version,
                "phpSelection": php_version,
            },
        )
        # Idempotent handling if site already exists
        err_msg = str(data.get("error_message", "")).lower()
        if data.get("createWebSiteStatus") != 1 and "already exists" not in err_msg:
            raise CyberPanelAPIError(
                f"CyberPanel createWebsite falló para {domain_name}: {data.get('error_message')}"
            )
        return data

    async def create_database(
        self,
        *,
        domain_name: str,
        db_name: str,
        db_user: str,
        db_password: str,
    ) -> dict[str, Any]:
        data = await self._cloud_post(
            "submitDBCreation",
            {
                "databaseWebsite": domain_name,
                "dbName": db_name,
                "dbUsername": db_user,
                "dbPassword": db_password,
            },
        )
        err_msg = str(data.get("error_message", "")).lower()
        if data.get("createDBStatus") != 1 and "already exists" not in err_msg:
            raise CyberPanelAPIError(
                f"CyberPanel create_database falló para {domain_name}: {data.get('error_message')}"
            )
        return data

    async def set_php_version(
        self,
        *,
        domain_name: str,
        php_version: str | None = None,
        max_wait_attempts: int = 10,
        retry_delay_seconds: float = 2.0,
    ) -> dict[str, Any]:
        target_php = php_version or self.config.CYBERPANEL_PHP_VERSION
        last_data: dict[str, Any] = {}
        for attempt in range(1, max_wait_attempts + 1):
            data = await self._cloud_post(
                "submitChangePHP",
                {
                    "childDomain": domain_name,
                    "domainName": domain_name,
                    "phpSelection": target_php,
                },
            )
            if data.get("changePHP") == 1:
                return data
            last_data = data
            err = str(data.get("error_message") or data.get("errorMessage") or "").lower()
            is_async_pending = "does not exist" in err or "matching query" in err
            if is_async_pending and attempt < max_wait_attempts:
                await asyncio.sleep(retry_delay_seconds)
                continue
            break

        raise CyberPanelAPIError(
            f"CyberPanel submitChangePHP ({target_php}) falló para {domain_name}: "
            f"{last_data.get('error_message') or last_data.get('errorMessage') or last_data}"
        )

    async def issue_ssl(
        self,
        *,
        domain_name: str,
        max_attempts: int = 4,
        retry_delays: tuple[float, ...] = (10.0, 15.0, 20.0),
    ) -> dict[str, Any]:
        """Issues TLS certificate via CyberPanel Cloud API with bounded retry for fresh DNS propagation."""
        last_data: dict[str, Any] = {}
        for attempt in range(1, max_attempts + 1):
            data = await self._cloud_post("issueSSL", {"virtualHost": domain_name})
            if data.get("SSL") == 1 or data.get("status") == 1:
                return data
            last_data = data
            if attempt < max_attempts:
                delay = retry_delays[min(attempt - 1, len(retry_delays) - 1)]
                await asyncio.sleep(delay)
        raise CyberPanelAPIError(
            f"CyberPanel issueSSL falló para {domain_name}: "
            f"{last_data.get('error_message') or last_data.get('errorMessage') or last_data}"
        )

    async def set_website_status(self, *, domain_name: str, suspend: bool) -> dict[str, Any]:
        state = "Suspend" if suspend else "Unsuspend"
        data = await self._post(
            "/api/submitWebsiteStatus",
            {"websiteName": domain_name, "state": state},
        )
        if data.get("websiteStatus") != 1 and data.get("status") != 1:
            raise CyberPanelAPIError(
                f"CyberPanel {state} falló para {domain_name}: {data.get('error_message')}"
            )
        return data
