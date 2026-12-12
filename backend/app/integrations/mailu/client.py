from typing import Any

import httpx

from app.integrations.mailu.config import MailuConfig, get_mailu_config
from app.integrations.mailu.exceptions import MailuAPIError, MailuConfigError


class MailuClient:
    """Official Mailu REST API v1 client (global admin token kept strictly in VPS 1 backend)."""

    def __init__(
        self,
        config: MailuConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_mailu_config()
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        token = self.config.MAILU_API_TOKEN.strip()
        if not token:
            raise MailuConfigError("MAILU_API_TOKEN no está configurado.")
        return {
            "Authorization": token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        allow_conflict: bool = False,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.MAILU_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            resp = await client.request(
                method.upper(),
                path,
                headers=self._headers(),
                json=json_body,
            )
            if allow_conflict and resp.status_code == 409:
                return {"status": "already_exists"}
            if not (200 <= resp.status_code < 300):
                raise MailuAPIError(
                    f"Mailu {method.upper()} {path} falló HTTP {resp.status_code}: {resp.text[:200]}",
                    status_code=resp.status_code,
                )
            if not resp.content:
                return {"ok": True}
            return resp.json()

    async def create_domain(
        self,
        *,
        domain_name: str,
        max_users: int,
        max_aliases: int,
        max_quota_bytes: int,
    ) -> dict[str, Any]:
        # Always pass explicit limits (never -1 unlimited defaults)
        return await self._request(
            "POST",
            "/domain",
            json_body={
                "name": domain_name,
                "max_users": max_users,
                "max_aliases": max_aliases,
                "max_quota_bytes": max_quota_bytes,
                "signup_enabled": False,
                "comment": f"Managed by GON.PE ({domain_name})",
            },
            allow_conflict=True,
        )

    async def generate_dkim(self, domain_name: str) -> dict[str, Any]:
        return await self._request("POST", f"/domain/{domain_name}/dkim")

    async def get_domain(self, domain_name: str) -> dict[str, Any]:
        return await self._request("GET", f"/domain/{domain_name}")

    async def create_user(
        self,
        *,
        email: str,
        password: str,
        quota_bytes: int,
        displayed_name: str | None = None,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/user",
            json_body={
                "email": email,
                "raw_password": password,
                "quota_bytes": quota_bytes,
                "displayed_name": displayed_name or email.split("@")[0],
                "enabled": True,
                "enable_imap": True,
                "enable_pop": False,
                "change_pw_next_login": False,
            },
            allow_conflict=True,
        )

    async def update_user(
        self,
        *,
        email: str,
        password: str | None = None,
        quota_bytes: int | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if password is not None:
            payload["raw_password"] = password
        if quota_bytes is not None:
            payload["quota_bytes"] = quota_bytes
        if enabled is not None:
            payload["enabled"] = enabled
        return await self._request("PATCH", f"/user/{email}", json_body=payload)

    async def create_alias(
        self,
        *,
        source_email: str,
        destinations: list[str],
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/alias",
            json_body={
                "email": source_email,
                "destination": destinations,
                "wildcard": False,
            },
            allow_conflict=True,
        )

    async def get_user(self, email: str) -> dict[str, Any]:
        return await self._request("GET", f"/user/{email}")

    async def delete_user(self, email: str) -> dict[str, Any]:
        """Deletes a mailbox and its mail. A mailbox already gone counts as deleted."""
        try:
            return await self._request("DELETE", f"/user/{email}")
        except MailuAPIError as exc:
            if exc.status_code == 404:
                return {"status": "not_found"}
            raise
