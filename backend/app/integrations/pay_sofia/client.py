import asyncio
import logging
from typing import Any

import httpx

from app.integrations.pay_sofia.config import PaySofiaConfig, get_pay_sofia_config
from app.integrations.pay_sofia.exceptions import (
    PaySofiaAPIError,
    PaySofiaConfigError,
    PaySofiaNetworkError,
)

logger = logging.getLogger("gonpe.integrations.pay_sofia")

RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


class PaySofiaClient:
    """Centralized async HTTP client for SOFIA PAY v0.1.0.

    - Never logs Authorization headers or raw credentials.
    - Applies strict timeouts and controlled retries only when idempotent.
    """

    def __init__(
        self,
        config: PaySofiaConfig | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config or get_pay_sofia_config()
        self._transport = transport

    def _build_headers(
        self,
        *,
        require_auth: bool = True,
        idempotency_key: str | None = None,
    ) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if require_auth:
            token = self.config.PAY_SOFIA_API_TOKEN.strip()
            if not token:
                raise PaySofiaConfigError(
                    "PAY_SOFIA_API_TOKEN no está configurado en el servidor backend."
                )
            headers["Authorization"] = f"Bearer {token}"
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        require_auth: bool = True,
    ) -> Any:
        headers = self._build_headers(
            require_auth=require_auth,
            idempotency_key=idempotency_key,
        )
        can_retry = method.upper() == "GET" or bool(idempotency_key)
        max_attempts = (self.config.PAY_SOFIA_MAX_RETRIES + 1) if can_retry else 1

        last_exc: Exception | None = None
        async with httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.PAY_SOFIA_TIMEOUT_SECONDS,
            transport=self._transport,
        ) as client:
            for attempt in range(1, max_attempts + 1):
                try:
                    response = await client.request(
                        method=method.upper(),
                        url=path,
                        headers=headers,
                        json=json_body,
                    )
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    last_exc = exc
                    logger.warning(
                        "PAY SOFIA network error on %s %s (attempt %s/%s): %s",
                        method.upper(),
                        path,
                        attempt,
                        max_attempts,
                        type(exc).__name__,
                    )
                    if attempt < max_attempts:
                        await asyncio.sleep(0.25 * attempt)
                        continue
                    raise PaySofiaNetworkError(
                        f"Error de comunicación con PAY SOFIA ({type(exc).__name__})."
                    ) from exc

                if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_attempts:
                    logger.warning(
                        "PAY SOFIA transient HTTP %s on %s %s (attempt %s/%s)",
                        response.status_code,
                        method.upper(),
                        path,
                        attempt,
                        max_attempts,
                    )
                    await asyncio.sleep(0.25 * attempt)
                    continue

                if 200 <= response.status_code < 300:
                    return response.json()

                body: Any = None
                try:
                    body = response.json()
                except Exception:
                    body = response.text[:300]

                logger.error(
                    "PAY SOFIA API error HTTP %s on %s %s",
                    response.status_code,
                    method.upper(),
                    path,
                )
                detail = body.get("detail") if isinstance(body, dict) else str(body)
                raise PaySofiaAPIError(
                    f"PAY SOFIA respondió HTTP {response.status_code}: {detail}",
                    status_code=response.status_code,
                    response_body=body,
                )

        raise PaySofiaNetworkError("No se pudo completar la solicitud hacia PAY SOFIA.") from last_exc

    async def health(self) -> dict[str, Any]:
        return await self.request("GET", "/health", require_auth=False)
